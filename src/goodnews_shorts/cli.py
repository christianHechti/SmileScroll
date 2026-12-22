"""Kommandozeile.

Die Befehle bilden die Stufengrenzen ab: ``make`` laeuft bis zum Zwischenstopp,
``render`` von dort bis zum MP4. Dazwischen liest ein Mensch 80 Woerter.
"""

from __future__ import annotations

import functools
from datetime import datetime
from pathlib import Path

import typer
from rich.console import Console
from rich.panel import Panel
from rich.table import Table

from . import __version__
from . import log as logmod
from .config import Style
from .errors import NotApprovedError, ShortsError
from .llm import load_env
from .project import Project, slugify

app = typer.Typer(
    add_completion=False,
    no_args_is_help=True,
    help="Vom Artikel-Link zum sendefertigen Short.",
)
out = Console()

OUTPUT_ROOT = "output"


# ---------------------------------------------------------------------------
# Gemeinsames
# ---------------------------------------------------------------------------


def _style(path: str | None = None) -> Style:
    try:
        style = Style.load(path)
    except FileNotFoundError as exc:
        raise ShortsError(str(exc), hint="Rufe shorts im Projektordner auf.") from exc
    load_env(style.root)
    return style


def _output_root(style: Style) -> Path:
    return style.root / OUTPUT_ROOT


def _project(ref: str, style: Style) -> Project:
    """Projekt aufloesen -- mit Meldung statt Traceback, wenn es nicht da ist."""
    try:
        return Project.resolve(ref, _output_root(style))
    except (FileNotFoundError, ValueError) as exc:
        raise ShortsError(str(exc), hint="Vorhandene Projekte zeigt 'shorts list'.") from exc


def _fail(exc: ShortsError) -> None:
    out.print()
    out.print(Panel(exc.message, title="Abbruch", border_style="red", title_align="left"))
    if exc.hint:
        out.print(f"[dim]{exc.hint}[/dim]")
    raise typer.Exit(exc.exit_code)


def _handle(fn):
    """Erwartbare Fehler als Meldung, nicht als Traceback.

    ``functools.wraps`` ist hier nicht Kosmetik: typer liest die Signatur der
    dekorierten Funktion, um die Optionen zu bauen. Ohne ``__wrapped__`` sieht
    es nur ``*args, **kwargs`` und jeder Befehl verlangt ein Argument 'args'.
    """

    @functools.wraps(fn)
    def wrapper(*args, **kwargs):
        try:
            return fn(*args, **kwargs)
        except ShortsError as exc:
            _fail(exc)

    return wrapper


def _cost_sink(project: Project):
    return project.add_cost


def _summarize_costs(project: Project) -> None:
    entries = project.read_costs()
    if not entries:
        return
    total = sum(e.usd for e in entries)
    tokens_in = sum(e.input_tokens for e in entries)
    tokens_out = sum(e.output_tokens for e in entries)
    gpu_s = sum(e.seconds for e in entries if e.kind == "gpu")

    def tausender(n: int) -> str:
        return f"{n:,}".replace(",", ".")  # nur die Zahl, nicht den Satz

    teile = [f"{total:.3f} USD"]
    if tokens_in or tokens_out:
        teile.append(f"{tausender(tokens_in)} Tokens ein, {tausender(tokens_out)} aus")
    if gpu_s:
        teile.append(f"{gpu_s:.0f}s Bildzeit")
    out.print(f"[dim]Kosten bisher: {'  |  '.join(teile)}[/dim]")


# ---------------------------------------------------------------------------
# make -- Stufen 1 bis 3
# ---------------------------------------------------------------------------


@app.command()
@_handle
def make(
    url: str = typer.Argument(..., help="Link auf den Artikel"),
    yes: bool = typer.Option(
        False,
        "--yes",
        "-y",
        help="Zwischenstopp ueberspringen. Der Notausgang, nicht der Normalfall.",
    ),
    ignore_robots: bool = typer.Option(False, "--ignore-robots", help="robots.txt uebergehen"),
    allow_paywall: bool = typer.Option(
        False, "--allow-paywall", help="Trotz erkannter Bezahlschranke fortfahren"
    ),
    style_file: str | None = typer.Option(None, "--style", help="Andere style.yaml verwenden"),
    verbose: bool = typer.Option(False, "--verbose", "-v"),
):
    """Stufen 1 und 2: Extraktion, Skript. Endet beim Zwischenstopp."""
    from .stages import extract as s_extract
    from .stages import script as s_script

    style = _style(style_file)
    logmod.setup(verbose=verbose)

    article = s_extract.extract(url, ignore_robots=ignore_robots, allow_paywall=allow_paywall)

    # Erst jetzt den Projektordner anlegen -- ein gescheiterter Abruf soll
    # keinen leeren Ordner hinterlassen. Der Name kommt vorlaeufig aus dem
    # Artikeltitel; Stufe 2 liefert spaeter den eigentlichen Slug. Scheitert
    # sie, bleibt trotzdem ein wiedererkennbarer Ordner zurueck.
    project = Project.create(
        _output_root(style), slug=slugify(article.title), url=article.url
    )
    logmod.setup(verbose=verbose, log_file=project.log_file)
    project.write_article(article)
    state = project.read_state()
    state.mark("extract")
    project.write_state(state)

    try:
        script = s_script.generate(article, style, on_cost=_cost_sink(project))
    except ShortsError:
        _summarize_costs(project)
        raise

    # Den Ordner auf den echten Slug umbenennen, jetzt wo er bekannt ist.
    project = _rename_to_slug(project, script.slug)
    project.write_script(script)
    state = project.read_state()
    state.slug = script.slug
    state.mark("script")
    project.write_state(state)
    s_script.write_markdown(script, project.script_md, article)

    _summarize_costs(project)
    _print_script(script, project)

    if yes:
        out.print("[yellow]--yes gesetzt: Zwischenstopp uebersprungen.[/yellow]")
        state = project.read_state()
        state.approved = True
        state.approved_at = datetime.now()
        state.notes["approved_via"] = "--yes"
        project.write_state(state)
        out.print(f"Weiter mit: [bold]shorts render {project.path.name}[/bold]")
        return

    out.print()
    out.print(
        Panel(
            f"Lies [bold]{project.script_md}[/bold] und aendere, was zu aendern ist.\n"
            f"Dann: [bold]shorts approve {project.path.name}[/bold]\n"
            f"Danach: [bold]shorts render {project.path.name}[/bold]",
            title="Zwischenstopp",
            border_style="cyan",
            title_align="left",
        )
    )


def _rename_to_slug(project: Project, slug: str) -> Project:
    """Der Ordner heisst <jahr>-<monat>-<tag>-<slug>; den Slug kennt erst Stufe 2."""
    day = "-".join(project.path.name.split("-")[:3])
    target = project.path.parent / f"{day}-{slug}"
    n = 2
    while target.exists() and target != project.path:
        target = project.path.parent / f"{day}-{slug}-{n}"
        n += 1
    if target == project.path:
        return project
    project.path.rename(target)
    return Project(target)


def _print_script(script, project: Project) -> None:
    table = Table(show_header=True, header_style="bold", box=None, padding=(0, 2))
    table.add_column("#", width=2, justify="right")
    table.add_column("Rolle", width=10)
    table.add_column("Text")
    for s in script.segments:
        style_ = "bold cyan" if s.punchline else ""
        table.add_row(str(s.index), s.role.value, s.text, style=style_)
    out.print()
    out.print(table)
    out.print()
    out.print(
        f"[dim]{script.word_count} Woerter, {len(script.segments)} Segmente "
        f"-> {project.path.name}[/dim]"
    )


# ---------------------------------------------------------------------------
# approve
# ---------------------------------------------------------------------------


@app.command()
@_handle
def approve(
    projekt: str = typer.Argument("latest", help="Projektordner, Slug oder 'latest'"),
    style_file: str | None = typer.Option(None, "--style"),
):
    """Freigabe erteilen. Uebernimmt Aenderungen aus script.md zurueck ins Skript."""
    from .stages import script as s_script

    style = _style(style_file)
    logmod.setup()
    project = _project(projekt, style)

    script = project.read_script()
    updated, changed = s_script.read_markdown_edits(project.script_md, script)
    if changed:
        project.write_script(updated)
        geaendert = ", ".join(map(str, changed))
        out.print(f"[green]Aenderungen uebernommen[/green] in Segment(en): {geaendert}")

    state = project.read_state()
    state.approved = True
    state.approved_at = datetime.now()
    if changed:
        state.notes["script_bearbeitet"] = changed
        state.text_geaendert()
    project.write_state(state)

    out.print(
        f"[green]Freigegeben.[/green] Weiter mit: "
        f"[bold]shorts render {project.path.name}[/bold]"
    )


# ---------------------------------------------------------------------------
# render -- Stufen 4 bis 6
# ---------------------------------------------------------------------------


def _require_approval(project: Project, force: bool) -> None:
    state = project.read_state()
    if state.approved or force:
        return
    raise NotApprovedError(
        "Das Skript ist noch nicht freigegeben.",
        hint=(
            f"Lies {project.script_md.name} und gib frei mit "
            f"'shorts approve {project.path.name}'. "
            "Der Zwischenstopp ist der Punkt, an dem aus einem generierten Video "
            "ein von dir verantwortetes wird."
        ),
    )


def _run_render(
    project: Project,
    style: Style,
    *,
    placeholder: bool,
    debug_overlay: bool | None,
    skip_voice: bool = False,
    skip_images: bool = False,
) -> Path:
    """Stufen 4 bis 6 auf einem vorbereiteten Projekt."""
    from . import export
    from .stages import images as s_images
    from .stages import metadata as s_metadata
    from .stages import render as s_render
    from .stages import voice as s_voice

    script = project.read_script()
    state = project.read_state()

    if skip_voice and state.done("voice"):
        timeline = project.read_timeline()
        out.print("[dim]Stufe 4 uebersprungen -- vorhandene Sprecherspur wird genutzt.[/dim]")
    else:
        timeline, script = s_voice.run(script, project, style, on_cost=_cost_sink(project))
        project.write_timeline(timeline)
        state = project.read_state()
        state.mark("voice")
        project.write_state(state)

    # Die Dateien entscheiden, nicht das Zustandsflag: Ein fehlendes Flag bei
    # vorhandenen Bildern kostete sonst eine Viertelstunde fuer byteweise
    # dieselben Bilder -- der Seed ist deterministisch.
    offen = [s.index for s in script.segments if not project.segment_image(s.index).exists()]
    if skip_images and not offen:
        out.print("[dim]Stufe 5 uebersprungen -- vorhandene Bilder werden genutzt.[/dim]")
        if not state.done("images"):
            state.mark("images")
            project.write_state(state)
    else:
        teilweise = skip_images and 0 < len(offen) < len(script.segments)
        if teilweise:
            out.print(f"[dim]Stufe 5: nur die {len(offen)} fehlenden Bilder.[/dim]")
        s_images.run(
            script,
            project,
            style,
            placeholder=placeholder,
            only=offen if teilweise else None,
            mit_thumbnail=None if not teilweise else not project.thumbnail.exists(),
            on_cost=_cost_sink(project),
        )
        state = project.read_state()
        state.mark("images")
        project.write_state(state)

    mp4 = s_render.run_stage(timeline, project, style, debug_overlay=debug_overlay)

    export.write_all(timeline, project, style)
    article = project.read_article()
    meta = s_metadata.build(script, article, timeline, style)
    s_metadata.write(meta, project.metadata_file)

    state = project.read_state()
    state.mark("render")
    project.write_state(state)
    return mp4


@app.command()
@_handle
def render(
    projekt: str = typer.Argument("latest", help="Projektordner, Slug oder 'latest'"),
    platzhalter_bilder: bool = typer.Option(
        False,
        "--platzhalter-bilder",
        help="Bilder ohne ComfyUI erzeugen -- nur zum Pruefen der Montage",
    ),
    debug_overlay: bool = typer.Option(
        False, "--debug-overlay", help="Sicherheitszonen ins Bild einblenden"
    ),
    force: bool = typer.Option(False, "--force", help="Ohne Freigabe rendern"),
    style_file: str | None = typer.Option(None, "--style"),
    verbose: bool = typer.Option(False, "--verbose", "-v"),
):
    """Stufen 4 bis 6: Sprachsynthese, Bilder, Montage. Erzeugt short.mp4."""
    style = _style(style_file)
    project = _project(projekt, style)
    logmod.setup(verbose=verbose, log_file=project.log_file)
    _require_approval(project, force)

    state = project.read_state()
    mp4 = _run_render(
        project,
        style,
        placeholder=platzhalter_bilder,
        debug_overlay=debug_overlay or None,
        skip_voice=state.done("voice"),
        skip_images=state.done("images"),
    )

    _summarize_costs(project)
    out.print()
    out.print(
        Panel(
            f"[bold]{mp4}[/bold]\n\n"
            f"Uploadfelder: {project.metadata_file.name}\n"
            f"Offene Timeline: {project.otio.name}, {project.kdenlive.name}\n\n"
            "Vor dem Hochladen: auf dem Telefon ansehen und die Kennzeichnung\n"
            "aus metadata.yaml setzen.",
            title="Fertig",
            border_style="green",
            title_align="left",
        )
    )


@app.command()
@_handle
def preview(
    projekt: str = typer.Argument("latest"),
    sekunden: float = typer.Option(1.0, "--sekunden", help="Dauer je Segment"),
    style_file: str | None = typer.Option(None, "--style"),
    verbose: bool = typer.Option(False, "--verbose", "-v"),
):
    """Erste Sekunde jedes Segments mit Debug-Overlay -- zum Pruefen der Sicherheitszonen."""
    from .stages import render as s_render

    style = _style(style_file)
    project = _project(projekt, style)
    logmod.setup(verbose=verbose, log_file=project.log_file)

    timeline = project.read_timeline()
    path = s_render.preview(timeline, project, style, seconds=sekunden)
    out.print(f"[green]Vorschau:[/green] {path}")


# ---------------------------------------------------------------------------
# redo-* -- einzelne Stufen wiederholen
# ---------------------------------------------------------------------------


@app.command(name="redo-script")
@_handle
def redo_script(
    projekt: str = typer.Argument("latest"),
    style_file: str | None = typer.Option(None, "--style"),
    verbose: bool = typer.Option(False, "--verbose", "-v"),
):
    """Skript neu erzeugen -- aus dem bereits extrahierten Artikel."""
    from .stages import script as s_script

    style = _style(style_file)
    project = _project(projekt, style)
    logmod.setup(verbose=verbose, log_file=project.log_file)

    article = project.read_article()
    script = s_script.generate(article, style, on_cost=_cost_sink(project))
    project.write_script(script)
    s_script.write_markdown(script, project.script_md, article)

    state = project.read_state()
    state.approved = False  # ein neues Skript braucht eine neue Freigabe
    state.approved_at = None
    state.invalidate_from("voice")
    state.mark("script")
    project.write_state(state)

    _summarize_costs(project)
    _print_script(script, project)
    out.print(f"\n[yellow]Freigabe zurueckgesetzt.[/yellow] Lies {project.script_md.name}.")


@app.command(name="redo-voice")
@_handle
def redo_voice(
    projekt: str = typer.Argument("latest"),
    style_file: str | None = typer.Option(None, "--style"),
    verbose: bool = typer.Option(False, "--verbose", "-v"),
):
    """Sprecherspur neu erzeugen -- nach Aenderungen am Text oder an der Stimme."""
    from .stages import script as s_script
    from .stages import voice as s_voice

    style = _style(style_file)
    project = _project(projekt, style)
    logmod.setup(verbose=verbose, log_file=project.log_file)

    script = project.read_script()
    updated, changed = s_script.read_markdown_edits(project.script_md, script)
    if changed:
        project.write_script(updated)
        script = updated
        out.print(f"[green]Aenderungen uebernommen[/green]: Segment {', '.join(map(str, changed))}")

    timeline, script = s_voice.run(script, project, style, on_cost=_cost_sink(project))
    project.write_timeline(timeline)
    state = project.read_state()
    state.mark("voice")
    state.unmark("render")
    project.write_state(state)

    _summarize_costs(project)
    out.print(
        f"[green]Sprecherspur neu:[/green] {timeline.speech_end_s:.1f}s "
        f"({timeline.video_duration_s:.1f}s mit Endcard)"
    )


@app.command(name="redo-images")
@_handle
def redo_images(
    projekt: str = typer.Argument("latest"),
    segmente: str = typer.Option(
        "", "--segmente", help="Nur diese Segmente, z. B. '2,5'. Leer bedeutet alle."
    ),
    platzhalter: bool = typer.Option(False, "--platzhalter-bilder"),
    thumbnail: bool = typer.Option(
        False, "--thumbnail", help="Auch beim Nachziehen einzelner Segmente das Vorschaubild neu."
    ),
    nur_thumbnail: bool = typer.Option(
        False, "--nur-thumbnail", help="Nur das Vorschaubild, keine Segmentbilder."
    ),
    variante: int = typer.Option(
        0,
        "--variante",
        help="Anderes Bild zum selben Prompt. 0 liefert bei gleichem Prompt dasselbe Bild.",
    ),
    style_file: str | None = typer.Option(None, "--style"),
    verbose: bool = typer.Option(False, "--verbose", "-v"),
):
    """Bilder neu erzeugen -- ganz oder einzeln."""
    from .stages import images as s_images

    style = _style(style_file)
    project = _project(projekt, style)
    logmod.setup(verbose=verbose, log_file=project.log_file)

    only = None
    if segmente.strip():
        try:
            only = [int(x) for x in segmente.replace(" ", "").split(",") if x]
        except ValueError as exc:
            raise ShortsError(f"--segmente erwartet Zahlen, bekam {segmente!r}") from exc

    script = project.read_script()

    if nur_thumbnail:
        ziel = s_images.thumbnail(
            script, project, style, placeholder=platzhalter, variante=variante
        )
        out.print(f"[green]Vorschaubild[/green] in {ziel}")
        return

    bilder = s_images.run(
        script,
        project,
        style,
        placeholder=platzhalter,
        only=only,
        mit_thumbnail=True if thumbnail else None,
        variante=variante,
        on_cost=_cost_sink(project),
    )
    state = project.read_state()
    state.mark("images")
    state.unmark("render")
    project.write_state(state)

    _summarize_costs(project)
    out.print(f"[green]{len(bilder)} Bild(er)[/green] in {project.images_dir}")
    if project.thumbnail.exists():
        out.print(f"Vorschaubild: {project.thumbnail}")


@app.command(name="redo-render")
@_handle
def redo_render(
    projekt: str = typer.Argument("latest"),
    debug_overlay: bool = typer.Option(False, "--debug-overlay"),
    style_file: str | None = typer.Option(None, "--style"),
    verbose: bool = typer.Option(False, "--verbose", "-v"),
):
    """Nur die Montage wiederholen -- Ton und Bilder bleiben, wie sie sind."""
    from . import export
    from .stages import metadata as s_metadata
    from .stages import render as s_render

    style = _style(style_file)
    project = _project(projekt, style)
    logmod.setup(verbose=verbose, log_file=project.log_file)

    timeline = project.read_timeline()
    mp4 = s_render.run_stage(timeline, project, style, debug_overlay=debug_overlay or None)
    export.write_all(timeline, project, style)
    meta = s_metadata.build(
        project.read_script(), project.read_article(), timeline, style
    )
    s_metadata.write(meta, project.metadata_file)

    state = project.read_state()
    state.mark("render")
    project.write_state(state)
    out.print(f"[green]Neu montiert:[/green] {mp4}")


# ---------------------------------------------------------------------------
# calibrate
# ---------------------------------------------------------------------------


@app.command()
@_handle
def calibrate(
    style_file: str | None = typer.Option(None, "--style"),
    verbose: bool = typer.Option(False, "--verbose", "-v"),
):
    """Sprechtempo der eingestellten Stimme messen und das Wortbudget ableiten."""
    from .calibrate import measure_rate, tempo_merken

    style = _style(style_file)
    logmod.setup(verbose=verbose)
    cal = measure_rate(style)
    tempo_merken(style, cal)

    table = Table(box=None, padding=(0, 2), show_header=True, header_style="bold")
    table.add_column("Probe", justify="right")
    table.add_column("Woerter", justify="right")
    table.add_column("Sekunden", justify="right")
    table.add_column("W/s", justify="right")
    for n, (woerter, sekunden) in enumerate(cal.samples, start=1):
        table.add_row(str(n), str(woerter), f"{sekunden:.2f}", f"{woerter / sekunden:.2f}")

    out.print()
    out.print(f"[bold]{cal.engine}[/bold] bei Tempo {style.voice.speed}")
    out.print()
    out.print(table)
    out.print()
    out.print(
        f"Sprechtempo: [bold]{cal.words_per_second:.2f} Woerter/s[/bold] "
        f"({cal.words_per_minute:.0f} WPM)"
    )
    segmente_max = style.structure.segments[1]
    out.print(f"Pausenbudget bei {segmente_max} Segmenten: {cal.pause_budget_s:.2f}s")
    out.print()
    unten, oben = cal.recommended_budget
    ist_unten, ist_oben = style.structure.word_budget
    passt = (unten, oben) == (ist_unten, ist_oben)
    out.print(
        f"Empfohlenes Wortbudget: [bold]{unten} bis {oben}[/bold] Woerter "
        f"(fuer {cal.target_duration_s:.0f}s Ziel, {cal.max_duration_s:.0f}s Maximum)"
    )
    out.print(f"In style.yaml steht: {ist_unten} bis {ist_oben}")
    if not passt:
        out.print()
        out.print("[yellow]Weicht ab.[/yellow] In style.yaml eintragen:")
        out.print(f"[dim]structure:\n  word_budget: [{unten}, {oben}][/dim]")
    else:
        out.print("[green]Passt.[/green]")


# ---------------------------------------------------------------------------
# status
# ---------------------------------------------------------------------------


@app.command()
@_handle
def status(
    projekt: str = typer.Argument("latest"),
    style_file: str | None = typer.Option(None, "--style"),
):
    """Zeigt, welche Stufen fertig sind und was als Naechstes ansteht."""
    from .project import STAGES

    style = _style(style_file)
    project = _project(projekt, style)
    state = project.read_state()

    labels = {
        "extract": "1 Extraktion",
        "script": "2 Skript",
        "voice": "4 Sprachsynthese",
        "images": "5 Bilder",
        "render": "6 Rendering",
    }
    table = Table(box=None, padding=(0, 2), show_header=False)
    for stage in STAGES:
        done = state.done(stage)
        table.add_row("[green]fertig[/green]" if done else "[dim]offen[/dim]", labels[stage])
    out.print()
    out.print(f"[bold]{project.path.name}[/bold]")
    out.print(f"[dim]{state.source_url}[/dim]")
    out.print()
    out.print(table)
    out.print()
    out.print(
        "Freigabe: [green]erteilt[/green]" if state.approved else "Freigabe: [yellow]offen[/yellow]"
    )
    _summarize_costs(project)


@app.command(name="list")
@_handle
def list_projects(style_file: str | None = typer.Option(None, "--style")):
    """Alle Projekte im Ausgabeordner."""
    style = _style(style_file)
    root = _output_root(style)
    if not root.exists():
        out.print("[dim]Noch keine Projekte.[/dim]")
        return
    dirs = sorted(d for d in root.iterdir() if (d / "state.json").exists())
    if not dirs:
        out.print("[dim]Noch keine Projekte.[/dim]")
        return
    table = Table(box=None, padding=(0, 2))
    table.add_column("Projekt")
    table.add_column("Stufen")
    table.add_column("Freigabe")
    for d in dirs:
        state = Project(d).read_state()
        table.add_row(
            d.name,
            f"{len(state.completed)}/6",
            "[green]ja[/green]" if state.approved else "[dim]nein[/dim]",
        )
    out.print(table)


@app.command(name="comfy-test")
@_handle
def comfy_test(
    style_file: str | None = typer.Option(None, "--style"),
    verbose: bool = typer.Option(False, "--verbose", "-v"),
):
    """Prueft die ComfyUI-Anbindung, bevor ein Video daran haengt."""
    import httpx

    from .stages.images import patch_workflow

    style = _style(style_file)
    logmod.setup(verbose=verbose)
    basis = style.comfy_url.rstrip("/")

    def zeile(ok: bool, text: str, detail: str = "") -> None:
        marke = "[green]ok[/green]  " if ok else "[red]fehlt[/red]"
        out.print(f"  {marke}  {text}" + (f"  [dim]{detail}[/dim]" if detail else ""))

    out.print()
    out.print(f"[bold]ComfyUI[/bold]  [dim]{basis}[/dim]")

    # 1. Erreichbarkeit
    geraet_typ = ""
    try:
        antwort = httpx.get(f"{basis}/system_stats", timeout=5.0)
        antwort.raise_for_status()
        stats = antwort.json()
        geraet = (stats.get("devices") or [{}])[0]
        geraet_typ = str(geraet.get("type", "")).lower()
        zeile(True, "erreichbar", geraet.get("name", ""))
    except httpx.HTTPError as exc:
        zeile(False, "nicht erreichbar", str(exc)[:60])
        out.print()
        raise ShortsError(
            f"Unter {basis} antwortet kein ComfyUI.",
            hint=(
                "Starten mit: python main.py --listen 127.0.0.1 --port 8188\n"
                "Anleitung: docs/comfyui.md"
            ),
        ) from exc

    # 2. Workflow-Vorlage
    pfad = style.asset(style.visual.workflow)
    if not pfad.exists():
        zeile(False, "Workflow-Vorlage", str(pfad))
        raise ShortsError(f"Workflow-Vorlage fehlt: {pfad}", hint="Siehe workflows/README.md")
    import json

    try:
        workflow = json.loads(pfad.read_text(encoding="utf-8"))
    except json.JSONDecodeError as exc:
        zeile(False, "Workflow lesbar", str(exc)[:60])
        raise ShortsError(f"{pfad.name} ist kein gueltiges JSON.") from exc
    if "nodes" in workflow:
        zeile(False, "Workflow im API-Format", "sieht nach UI-Format aus")
        raise ShortsError(
            f"{pfad.name} ist im UI-Format gespeichert.",
            hint="In ComfyUI 'Export (API)' verwenden, nicht 'Save'.",
        )
    zeile(True, "Workflow-Vorlage", pfad.name)

    # fp8-Gewichte sind eine NVIDIA-Optimierung. Auf Apple Silicon scheitert
    # schon das Lesen: "RuntimeError: Undefined type Float8_e4m3fn". Das faellt
    # sonst erst beim ersten Bild auf, nach Minuten Rechenzeit.
    if geraet_typ == "mps":
        fp8 = sorted(
            {
                str(wert)
                for knoten in workflow.values()
                if isinstance(knoten, dict)
                for wert in knoten.get("inputs", {}).values()
                if isinstance(wert, str) and "fp8" in wert.lower()
            }
        )
        if fp8:
            zeile(False, "Gewichtsformat", "fp8 rechnet auf MPS nicht")
            raise ShortsError(
                f"Der Workflow verweist auf fp8-Gewichte: {', '.join(fp8)}",
                hint=(
                    "Auf Apple Silicon die bf16-Fassung verwenden -- dieselbe Datei "
                    "ohne '-fp8' im Namen. Siehe docs/comfyui.md."
                ),
            )
        zeile(True, "Gewichtsformat", "kein fp8 (auf MPS nicht rechenbar)")

    # 3. Patchen -- findet die Pipeline Prompt, Seed und Format?
    try:
        gepatcht = patch_workflow(
            workflow, prompt="probe", negative="nichts", seed=1234, style=style
        )
    except ShortsError as exc:
        zeile(False, "Prompt-Knoten gefunden", exc.message)
        raise
    zeile(True, "Prompt-Knoten gefunden")

    seeds = [k for k, n in gepatcht.items() if n.get("inputs", {}).get("seed") == 1234]
    seeds += [k for k, n in gepatcht.items() if n.get("inputs", {}).get("noise_seed") == 1234]
    zeile(bool(seeds), "Seed setzbar", "sonst sind Bilder nicht reproduzierbar")

    passend = [
        k
        for k, n in gepatcht.items()
        if n.get("inputs", {}).get("width") == style.visual.width
        and n.get("inputs", {}).get("height") == style.visual.height
    ]
    zeile(bool(passend), f"Format {style.visual.width}x{style.visual.height} setzbar")

    # 4. Sind die Modelle, die der Workflow nennt, wirklich installiert?
    try:
        vorhanden = httpx.get(f"{basis}/object_info", timeout=20.0).json()
    except (httpx.HTTPError, json.JSONDecodeError):
        vorhanden = {}
    fehlend = []
    for knoten in workflow.values():
        if not isinstance(knoten, dict):
            continue
        typ = knoten.get("class_type", "")
        info = vorhanden.get(typ)
        if info is None:
            fehlend.append(f"Knotentyp {typ}")
            continue
        erlaubt = info.get("input", {}).get("required", {})
        for feld, wert in knoten.get("inputs", {}).items():
            regel = erlaubt.get(feld)
            if isinstance(regel, list) and regel and isinstance(regel[0], list):
                if isinstance(wert, str) and wert not in regel[0]:
                    fehlend.append(f"{feld}={wert}")
    if fehlend:
        zeile(False, "Modelle und Knoten", ", ".join(sorted(set(fehlend))[:4]))
    else:
        zeile(True, "Modelle und Knoten vorhanden")

    out.print()
    if fehlend:
        out.print("[yellow]Der Workflow verweist auf etwas, das ComfyUI nicht kennt.[/yellow]")
        out.print("[dim]Workflow in ComfyUI oeffnen, lauffaehig machen und per[/dim]")
        out.print(f"[dim]'Export (API)' neu speichern nach {pfad}.[/dim]")
    else:
        out.print(
            "[green]Die Anbindung steht.[/green] "
            "Bilder entstehen jetzt ohne --platzhalter-bilder."
        )

    # Die Anbindung kann stehen und der Lauf trotzdem scheitern -- auf 16 GB
    # entscheidet der freie Speicher darueber, ob gerechnet oder ausgelagert
    # wird. Das gehoert hierher, weil das der Befehl ist, den man vorher
    # laufen laesst.
    from .speicher import lage as speicherlage

    jetzt = speicherlage()
    if jetzt is not None:
        farbe = "yellow" if jetzt.knapp else "dim"
        out.print(f"\n[{farbe}]Speicher: {jetzt.als_satz()}.[/{farbe}]")
        if jetzt.knapp:
            out.print(
                "[yellow]Das ist knapp fuer die Bildgenerierung.[/yellow] "
                "[dim]Rechne mit deutlich laengeren Zeiten oder einem Abbruch.\n"
                "Browser schliessen bringt am meisten.[/dim]"
            )


@app.command()
@_handle
def veroeffentlichen(
    projekt: str = typer.Argument("latest"),
    nur: str | None = typer.Option(None, "--nur", help="youtube oder tiktok"),
    erneut: bool = typer.Option(
        False, "--erneut", help="Auch wo schon hochgeladen -- erzeugt ein Duplikat"
    ),
    style_file: str | None = typer.Option(None, "--style"),
    verbose: bool = typer.Option(False, "--verbose", "-v"),
):
    """short.mp4 auf YouTube und TikTok veroeffentlichen.

    Verbunden wird einmalig ueber die Oberflaeche (shorts web).
    """
    from . import veroeffentlichen as v
    from .project import PLATTFORMEN

    style = _style(style_file)
    project = _project(projekt, style)
    logmod.setup(verbose=verbose, log_file=project.log_file)

    if nur is not None and nur not in dict(PLATTFORMEN):
        raise ShortsError(f"Unbekannte Plattform {nur!r}.", hint="youtube oder tiktok")
    ergebnisse = v.veroeffentlichen(
        project,
        style,
        [nur] if nur else None,
        notiz=lambda t: out.print(f"  {t}"),
        erneut=erneut,
    )
    out.print(f"[green]{v.zusammenfassung(ergebnisse)}[/green]")
    for e in ergebnisse:
        if e.url:
            out.print(f"  {e.url}")


@app.command()
@_handle
def nachtlauf(
    projekte: list[str] | None = typer.Argument(  # noqa: B008 -- so will es typer
        None, help="Projekte; ohne Angabe alle freigegebenen ohne fertiges Video."
    ),
    nur_pruefen: bool = typer.Option(
        False, "--nur-pruefen", help="Nur urteilen, nichts nachrechnen."
    ),
    bis: str = typer.Option("", "--bis", help="Spaetestens um diese Uhrzeit aufhoeren (HH:MM)."),
    style_file: str | None = typer.Option(None, "--style"),
    verbose: bool = typer.Option(False, "--verbose", "-v"),
):
    """Bilder pruefen und beanstandete neu rechnen, bis alle passen."""
    from . import nachtlauf as nl

    style = _style(style_file)
    logmod.setup(verbose=verbose)
    if projekte:
        ziel = [_project(ref, style) for ref in projekte]
    else:
        ziel = nl.kandidaten(_output_root(style))
    if not ziel:
        out.print("Kein freigegebenes Projekt ohne fertiges Video.")
        return
    ende = datetime.strptime(bis, "%H:%M").time() if bis else None

    bilanz = nl.run(
        ziel,
        style,
        melde=lambda text: out.print(f"[dim]{datetime.now():%H:%M:%S}[/dim]  {text}"),
        bis=ende,
        nur_pruefen=nur_pruefen,
    )
    for name, nummer in bilanz.offen:
        bild = "Vorschaubild" if nummer == 0 else f"Bild {nummer}"
        out.print(f"  [yellow]offen[/yellow]  {name}  {bild}")


@app.command()
@_handle
def web(
    port: int = typer.Option(8765, "--port", help="Port fuer den lokalen Server"),
    host: str = typer.Option("127.0.0.1", "--host"),
    oeffnen: bool = typer.Option(True, "--oeffnen/--nicht-oeffnen", help="Browser aufmachen"),
    wlan: bool = typer.Option(
        False, "--wlan", help="Zusaetzlich im WLAN erreichbar machen (HTTPS, mit Schluessel)"
    ),
    wlan_port: int = typer.Option(8443, "--wlan-port"),
    autopilot: bool = typer.Option(
        True, "--autopilot/--ohne-autopilot",
        help="Themensuche nach Zeitplan und Hochladen (style.yaml: autopilot)",
    ),
    style_file: str | None = typer.Option(None, "--style"),
):
    """Die Oberflaeche im Browser starten."""
    import threading
    import webbrowser

    from .web import starte_server

    style = _style(style_file)
    logmod.setup()
    adresse = f"http://{host}:{port}"

    from .veroeffentlichen.zugang import herkunft

    schluessel = "\n".join(
        f"{name}: {herkunft(p, style.root / '.env')}"
        for p, name in (("youtube", "YouTube"), ("tiktok", "TikTok"))
    )
    zugang = None
    handy = ""
    if wlan:
        from .web.wlan import einrichten

        zugang = einrichten(style.root)
        handy = (
            "\n\n[bold]Vom Handy (gleiches WLAN):[/bold]\n"
            + "\n".join(zugang.links(wlan_port))
            + f"\nSchluessel: [bold]{zugang.schluessel}[/bold]"
            + "\nEinmalig das Zertifikat aufs iPhone: Anleitung unter /wlan"
        )
    out.print()
    out.print(
        Panel(
            f"[bold]{adresse}[/bold]{handy}\n\n{schluessel}\n\nZum Beenden Strg+C.",
            title="Oberflaeche laeuft",
            border_style="green",
            title_align="left",
        )
    )
    if oeffnen:
        threading.Timer(1.0, lambda: webbrowser.open(adresse)).start()
    try:
        starte_server(
            style, host=host, port=port, wlan_zugang=zugang, wlan_port=wlan_port,
            autopilot=autopilot,
        )
    except KeyboardInterrupt:
        out.print("\n[dim]Beendet.[/dim]")


@app.command()
@_handle
def fakten(
    projekt: str = typer.Argument("latest"),
    style_file: str | None = typer.Option(None, "--style"),
):
    """Skript gegen den Artikel pruefen lassen -- eine Hilfe beim Freigeben, kein Urteil."""
    from .stages import fakten as s_fakten

    style = _style(style_file)
    project = _project(projekt, style)
    bericht = s_fakten.pruefen(
        project.read_article(), project.read_script(), style, on_cost=project.add_cost
    )
    s_fakten.ablegen(project, bericht)
    out.print()
    if not bericht.sichtbar:
        out.print(f"[green]{bericht.modell} hat nichts markiert.[/green]")
    for b in bericht.sichtbar:
        farbe = "red" if b.severity is s_fakten.Schwere.BLOCKER else "yellow"
        art = "ungedeckt" if b.severity is s_fakten.Schwere.BLOCKER else "zugespitzt"
        out.print(f"[{farbe}]Segment {b.segment_index}, {art}:[/{farbe}] {b.claim}")
        out.print(f"  {b.reason}")
        if b.source_quote:
            out.print(f"  [dim]Im Artikel: {b.source_quote}[/dim]")
        if b.suggestion:
            out.print(f"  [dim]Vorschlag: {b.suggestion}[/dim]")
    out.print()


@app.command(name="themen")
@_handle
def themen(
    ohne_bewertung: bool = typer.Option(
        False, "--ohne-bewertung", help="Nur Feeds lesen und aussortieren, kein Sprachmodell"
    ),
    style_file: str | None = typer.Option(None, "--style"),
    verbose: bool = typer.Option(False, "--verbose", "-v"),
):
    """Themensuche: Feeds lesen, bewerten lassen, die besten vorschlagen."""
    from . import themensuche

    style = _style(style_file)
    logmod.setup(verbose=verbose)
    liste = themensuche.suchen(style, _output_root(style), bewerten_lassen=not ohne_bewertung)
    datei = themensuche.speichern(liste, style)

    out.print()
    weg = ", ".join(f"{k} {v}" for k, v in liste.aussortiert.items()) or "nichts"
    out.print(f"{liste.gelesen} Meldungen gelesen, aussortiert: {weg}.")
    if liste.bewertet:
        out.print(f"{liste.bewertet} bewertet von {liste.modell}.")
    for name, grund in liste.feedfehler.items():
        out.print(f"  [yellow]Feed fehlt[/yellow]  {name}: {grund}")

    if ohne_bewertung:
        out.print(f"{len(liste.kandidaten)} Meldungen gingen zur Bewertung.")
    elif not liste.kandidaten:
        out.print(
            f"[yellow]Kein Thema mit mindestens {style.themensuche.mindestpunkte} Punkten.[/yellow]"
        )
    else:
        t = Table(show_lines=True)
        t.add_column("Pkt", justify="right")
        t.add_column("Thema")
        t.add_column("Quelle")
        for k in liste.kandidaten:
            m = k.meldung
            t.add_row(
                str(k.punkte),
                f"[bold]{m.titel}[/bold]\n[dim]{k.grund}[/dim]\n{m.url}"
                + (f"\n-> {k.projekt}" if k.projekt else ""),
                f"{m.quelle} ({m.sprache})\n{k.art}",
            )
        out.print(t)
        if style.themensuche.skripte_schreiben:
            out.print("Skripte stehen bereit. Lesen und freigeben: [bold]uv run shorts web[/bold]")
        else:
            out.print("Weiter mit: [bold]uv run shorts make <link>[/bold]")
    for v in liste.verworfen:
        out.print(
            f"  [yellow]übersprungen[/yellow] ({v.art}) {v.kandidat.meldung.titel}"
            f"  [dim]{v.kandidat.meldung.url}[/dim]"
        )
    out.print(f"[dim]Liste: {datei}[/dim]")


@app.command()
@_handle
def zahlen(
    min_alter: float = typer.Option(
        2.0, "--min-alter", help="In die Mediane nur Videos, die so viele Tage online sind"
    ),
    style_file: str | None = typer.Option(None, "--style"),
    verbose: bool = typer.Option(False, "--verbose", "-v"),
):
    """YouTube-Zahlen je Video abholen, speichern und nach Prompt-Fassung zeigen."""
    from datetime import UTC

    from . import zahlen as zahlenmod
    from .veroeffentlichen import gueltiges_token, neuer_client
    from .veroeffentlichen.zugang import Tokenablage

    style = _style(style_file)
    logmod.setup(verbose=verbose)
    load_env(style.root)
    ausgabe = _output_root(style)
    with neuer_client() as client:
        token = gueltiges_token("youtube", Tokenablage(style.root), client)
        werte = zahlenmod.abholen(client, token, ausgabe)
    pfad = zahlenmod.speichern(werte, ausgabe / "zahlen")
    jetzt = datetime.now(UTC)

    table = Table(box=None, padding=(0, 2))
    rechts = ("Aufrufe", "geblieben", "Ø s", "Ø gesehen")
    for spalte in ("online seit", *rechts, "Fassung", "Titel"):
        table.add_column(spalte, justify="right" if spalte in rechts else "left")
    for z in sorted(werte, key=lambda v: v.veroeffentlicht, reverse=True):
        a = z.analytics
        geblieben = zahlenmod.geblieben_prozent(z)
        table.add_row(
            z.veroeffentlicht[:10],
            str(z.aufrufe),
            f"{geblieben:.0f} %" if geblieben is not None else "–",
            f"{a['averageViewDuration']:.0f}" if "averageViewDuration" in a else "–",
            f"{a['averageViewPercentage']:.0f} %" if "averageViewPercentage" in a else "–",
            "Rückblick" if z.rueckblick else (f"v{z.prompt_fassung}" if z.prompt_fassung else ""),
            z.titel.split(" #")[0][:60],
        )
    out.print(table)
    out.print()
    out.print(
        "[bold]Kurzvideos je Prompt-Fassung[/bold] "
        f"[dim](mindestens {min_alter:g} Tage online)[/dim]"
    )
    for g in zahlenmod.nach_fassung(werte, jetzt, min_alter):
        p = g.median_gesehen_prozent
        gesehen = f", Ø gesehen {p:.0f} %" if p is not None else ""
        b = g.median_geblieben_prozent
        geblieben = f", geblieben {b:.0f} %" if b is not None else ""
        median = f"Median {g.median_aufrufe:.0f} Aufrufe, {g.unter_100} unter 100"
        out.print(f"  {g.name:12} {g.anzahl:3} Videos, {median}{geblieben}{gesehen}")
    out.print(f"\n[dim]Gespeichert: {pfad}[/dim]")


@app.command(name="llm-test")
@_handle
def llm_test(
    style_file: str | None = typer.Option(None, "--style"),
    verbose: bool = typer.Option(False, "--verbose", "-v"),
):
    """Prueft die Anbindung ans Sprachmodell, bevor ein Skript daran haengt."""
    import time

    from pydantic import BaseModel

    from . import llm

    style = _style(style_file)
    logmod.setup(verbose=verbose)
    cfg = style.llm

    def zeile(ok: bool, text: str, detail: str = "") -> None:
        marke = "[green]ok[/green]  " if ok else "[red]fehlt[/red]"
        out.print(f"  {marke}  {text}" + (f"  [dim]{detail}[/dim]" if detail else ""))

    out.print()
    ziel = cfg.basis_url if cfg.anbieter == "openai" else "Claude-API"
    out.print(f"[bold]Sprachmodell[/bold]  [dim]{cfg.anbieter} -- {ziel}[/dim]")

    if not llm.hat_schluessel(cfg):
        name = llm.OPENAI_SCHLUESSEL if cfg.anbieter == "openai" else "ANTHROPIC_API_KEY"
        zeile(False, "Schluessel", f"{name} in .env")
        raise ShortsError(f"Kein {name} gefunden.", hint=f"In .env eintragen: {name}=...")
    zeile(True, "Schluessel vorhanden")

    if cfg.anbieter == "openai":
        modelle = llm.openai_modelle(cfg)
        zeile(True, "erreichbar", ", ".join(modelle) or "keine Modelle gemeldet")
        if cfg.model not in modelle:
            zeile(False, "Modell", f"'{cfg.model}' bietet der Server nicht an")
            raise ShortsError(
                f"Das Modell '{cfg.model}' gibt es auf dem Server nicht.",
                hint="llm.model in style.yaml auf einen dieser Namen setzen: "
                + ", ".join(modelle),
            )
        zeile(True, "Modell", cfg.model)
        if cfg.skript_model != cfg.model:
            if cfg.skript_model not in modelle:
                zeile(False, "Skriptmodell", f"'{cfg.skript_model}' bietet der Server nicht an")
                raise ShortsError(
                    f"Das Skriptmodell '{cfg.skript_model}' gibt es auf dem Server nicht.",
                    hint="llm.skript_modell in style.yaml auf einen dieser Namen setzen: "
                    + ", ".join(modelle),
                )
            zeile(True, "Skriptmodell", cfg.skript_model)

    class Probe(BaseModel):
        hauptstadt: str
        einwohner_millionen: float

    beginn = time.monotonic()
    antwort = llm.structured(
        schema=Probe,
        system="Antworte knapp und sachlich.",
        user="Nenne die Hauptstadt von Oesterreich und ihre Einwohnerzahl in Millionen.",
        model=cfg.model,
        max_tokens=cfg.max_tokens,
        stage="test",
        cfg=cfg,
    )
    dauer = time.monotonic() - beginn
    zeile(True, "Strukturierte Antwort", f"{antwort.hauptstadt}, {dauer:.1f} s")
    out.print()
    out.print("Die Anbindung steht. Stufe 2 kann Skripte erzeugen.")


@app.command()
def version():
    """Version anzeigen."""
    out.print(f"goodnews-shorts {__version__}")


if __name__ == "__main__":  # pragma: no cover
    app()
