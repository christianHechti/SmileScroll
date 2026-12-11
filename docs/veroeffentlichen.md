# Direkt veröffentlichen

Ein Knopf unter dem fertigen Video lädt `short.mp4` auf YouTube. TikTok hat
eine eigene Seite und ist bis zum Audit abgeschaltet — warum, steht unter
„TikTok: auf dem Weg zum Audit".
Dieser Text sagt, was einmalig einzurichten ist — und was der Knopf auch nach
der Einrichtung **nicht** kann, weil es bei den Plattformen liegt.

> **Nie live gelaufen.** Gebaut nach den Dokumentationen beider Plattformen
> (Stand September 2026), getestet mit nachgebauten Antworten
> (`tests/test_direkt_veroeffentlichen.py`). Ob die Plattformen wirklich so
> antworten, zeigt erst der erste echte Upload. Der Abschnitt „Beim ersten
> echten Lauf prüfen" unten sagt, worauf zu achten ist.

---

## Die ehrliche Erwartung vorab

| | Ohne Prüfung durch die Plattform | Wie die Prüfung heißt |
|---|---|---|
| YouTube | Laut Dokumentation setzt Google Uploads aus ungeprüften API-Projekten auf **privat**. Beim ersten echten Upload meldete YouTube aber `public` — offen, siehe unten | *YouTube API Services – Audit and Quota Extension Form* |
| TikTok | Das **ganze TikTok-Konto** muss beim Upload privat sein, sonst lehnt TikTok ab. Höchstens fünf Nutzer in 24 Stunden | *Audit* der App im TikTok-Entwicklerportal |

---

## YouTube einrichten

1. In der [Google Cloud Console](https://console.cloud.google.com/) ein
   Projekt anlegen.
2. Unter *APIs & Dienste → Bibliothek* die **YouTube Data API v3** aktivieren.
3. Unter *OAuth-Zustimmungsbildschirm*: Typ **Extern**, Name frei wählbar,
   dein Google-Konto als **Testnutzer** eintragen.
4. Unter *Anmeldedaten → Anmeldedaten erstellen → OAuth-Client-ID*: Typ
   **Desktop-App**. Einen Rückweg muss man dort nicht eintragen — Desktop-Apps
   dürfen jeden Port auf `127.0.0.1` benutzen.
5. Client-ID und Clientschlüssel in `.env`:
   ```
   YOUTUBE_CLIENT_ID=….apps.googleusercontent.com
   YOUTUBE_CLIENT_SECRET=…
   ```
6. `uv run shorts web` neu starten, ein fertiges Projekt öffnen, bei YouTube
   auf **Verbinden** klicken und mit dem Kanal-Konto anmelden. Google warnt,
   die App sei nicht geprüft — das ist deine eigene, also *Weiter*.

**Rechte (seit 23.11.2026).** Die Anmeldung fragt nach drei Bereichen:
`youtube.upload` zum Hochladen, dazu lesend `youtube.readonly` (Aufrufe,
Likes, Kommentare je Video) und `yt-analytics.readonly` (Wiedergabedauer,
Zuschauerbindung). Dafür müssen in der Google Cloud Console unter *APIs &
Dienste → Bibliothek* die **YouTube Data API v3** und die **YouTube
Analytics API** aktiviert sein, und unter *Google Auth Platform →
Datenzugriff* stehen beide Lesebereiche. Abgeholt werden die Zahlen noch
nicht (`backlog.md`, „Prompt nach gemessenen Zahlen“). Eine ältere Anmeldung
mit nur `youtube.upload` lädt weiter hoch; die Einstellungsseite zeigt unter
„Es fehlt“, dass für die Zahlen einmal neu verbunden werden muss.

**Die Sieben-Tage-Falle.** Solange der Zustimmungsbildschirm auf „Testing"
steht, verfällt die Anmeldung nach sieben Tagen. Die Oberfläche sagt dann
„Neu verbinden". Abhilfe wäre der Status **In Produktion** — das geht für
diese App nicht: Google verlangt dafür eine Prüfung von Branding und
Website (versucht am 20.11.2026). Sie bleibt im Testmodus; das eigene
Konto muss unter *Zielgruppe → Testnutzer* stehen.

**Kontingent.** Laut Dokumentation 100 Uploads am Tag je Projekt. Für diesen
Kanal kein Engpass.

---

## TikTok: als Entwurf in den Posteingang (seit 08.10.2026)

Der Direct-Post-Audit wurde am 05.10.2026 abgelehnt (Referenz
20261005090235), ohne konkreten Grund — nur mit Verweis auf die
[Content Sharing Guidelines](https://developers.tiktok.com/docs/en/content-sharing-guidelines).
Wahrscheinliche Gründe: das Kanallogo im Video (Abschnitt 8: kein Branding
auf geteilten Inhalten), der Link im vorgeschlagenen Text, die deutschen
statt der vorgeschriebenen englischen Pflichttexte — und grundsätzlich
Abschnitt 9: Direct Post ist nicht für Werkzeuge gedacht, die nur ein
einziger Kanal benutzt.

**Nachgelesen am 17.11.2026:** Der letzte Grund ist der entscheidende. Die
Guidelines nennen als unzulässig wörtlich „A utility tool to help upload
contents to the account(s) you or your team manages", die App Review
Guidelines „Apps must not be for private or personal use". Ein neuer Antrag
lohnt sich erst, wenn andere Kanäle das Werkzeug als Dienst nutzen
(`backlog.md`).

Deshalb jetzt der andere Weg der Content Posting API: **Upload to Inbox**
(Scope `video.upload`). Auf der Projektseite schickt **Als Entwurf an
TikTok** das fertige Video in den Posteingang der TikTok-App. Dort tippt man
auf die Benachrichtigung, fügt den Text ein (unter „Zum Hochladen“ kopieren),
wählt Sound und Sichtbarkeit und postet selbst. Danach auf der Projektseite
unter „Veröffentlicht“ TikTok abhaken und den Link eintragen.

Die Vorgaben für die Upload-Seite gelten hier nicht — die App veröffentlicht
nichts, sie liefert nur die Datei. Ein Direct-Post-Audit ist nicht nötig.

**Einmalig im Entwicklerportal:** Der Scope `video.upload` muss für die App
freigeschaltet sein (Products → Content Posting API). Danach TikTok auf der
Projektseite **trennen und neu verbinden** — erst die neue Anmeldung bringt
das Recht mit. Fehlt der Scope im Portal, lehnt TikTok schon die Anmeldung
ab.

Die Direct-Post-Seite (`/projekt/<name>/tiktok`) ist am 23.11.2026 aus dem
Code entfernt worden; sie steht in der Git-Geschichte (Commit 6dc8077 und
davor).

## TikTok: auf dem Weg zum Audit (bis 05.10.2026)

**Stand 28.09.2026:** Website mit Datenschutzerklärung, Nutzungsbedingungen
und Impressum steht (smilescroll.de), die Upload-Seite nach TikToks Vorgaben
ist gebaut. Bis zum Audit lädst du TikTok weiter von Hand hoch; eingeschaltet
wird TikTok nur zum Testen mit einem privaten Testkonto.

**Stand 29.09.2026: erster echter Upload in der Sandbox gelungen**
(Testkonto `testotestotesto2`, „Housing First", `SELF_ONLY`). Verbinden über
Login Kit mit PKCE, Kontoabfrage, Upload in einem Stück und Standabfrage bis
`PUBLISH_COMPLETE` liefen wie gebaut. Gelernt dabei:

- **Das Testkonto muss wirklich privat sein**, nicht nur der Beitrag. Mit
  öffentlichem Testkonto kam `unaudited_client_can_only_post_to_private_accounts`.
- **Man sieht es an `creator_info`:** Ein öffentliches Konto bekam
  `PUBLIC_TO_EVERYONE, MUTUAL_FOLLOW_FRIENDS, SELF_ONLY` angeboten, dasselbe
  Konto privat `FOLLOWER_OF_CREATOR, MUTUAL_FOLLOW_FRIENDS, SELF_ONLY`. Fehlt
  „Alle", ist das Konto privat.
- **Bei `SELF_ONLY` gibt es keine Beitragsnummer.** Vermerkt wird die
  `publish_id`, verlinkt das Profil statt des Videos — wie vorhergesagt.
- **Passkeys gehen im Browser-Bereich der Claude-App nicht.** Verbinden im
  normalen Browser unter `http://127.0.0.1:8765` (nicht `localhost`).

Nach dem Audit muss TikTok **neu verbunden** werden: Das gespeicherte Token
gehört dem Testkonto, und die Production-App hat andere Schlüssel.

**Warum der Audit nötig ist.** Ohne ihn verlangt TikTok, dass das *ganze
Konto* beim Upload privat ist: „All user accounts must be set to private at
posting time" (TikTok, Content Sharing Guidelines). Die erste Fassung dieser
Anleitung empfahl `SELF_ONLY` für den einzelnen Beitrag — das war falsch.

**Erwogen und verworfen:** *Entwurf in die App* (`/v2/post/publish/inbox/video/init/`,
Scope `video.upload`). Die Bildunterschrift lässt sich dort nicht mitgeben,
der Gewinn gegenüber dem Browser-Upload ist klein.

### Die TikTok-Seite (entfernt am 23.11.2026)

Für Direct Post gab es eine eigene Seite nach TikToks Vorgaben für die
Upload-Seite: Kontoname, Sichtbarkeit ohne Voreinstellung, Kommentare/Duett/
Stitch nicht vorgewählt, Kennzeichnung kommerzieller Inhalte, Vorschau,
ausdrückliche Zustimmung. Nach dem abgelehnten Audit war sie nicht mehr
verlinkt; mit dem Aufräumen am 23.11.2026 ist sie samt Prüfregeln und Tests
entfernt. Wer sie für einen gehosteten Dienst wieder braucht
(`docs/backlog.md`, „Direkt auf TikTok posten"), holt sie aus der
Git-Geschichte.

### Fahrplan

1. **Entwicklerkonto und App** auf [developers.tiktok.com](https://developers.tiktok.com/),
   Plattform **Desktop**. Icon: `assets/marke/app_icon_papier.png`
   (1024×1024). Nutzungsbedingungen `https://smilescroll.de/nutzungsbedingungen.html`,
   Datenschutz `https://smilescroll.de/datenschutz.html`. Die Domain muss
   verifiziert werden (DNS-Eintrag oder Signaturdatei).
2. **Produkte** Login Kit und Content Posting API (mit **Direct Post**),
   Berechtigungen `user.info.basic` und `video.publish`. Redirect URI genau
   so — TikTok vergleicht zeichengenau:
   `http://127.0.0.1:8765/verbinden/tiktok/zurueck`
3. **Sandbox** mit eigenen Schlüsseln in `.env` (`TIKTOK_CLIENT_KEY`,
   `TIKTOK_CLIENT_SECRET`); ein **zweites, privates TikTok-Konto** als
   Testnutzer.
4. **Testen:** in `style.yaml` `upload.plattformen: [youtube, tiktok]`,
   Oberfläche neu starten, TikTok mit dem Testkonto verbinden, über die
   TikTok-Seite posten.
5. **Demovideo** (⌘⇧5): Verbinden, TikTok-Seite mit allen Wahlmöglichkeiten,
   Posten, Stand auf der Projektseite, das Video in der TikTok-App.
6. **App-Prüfung** einreichen, danach das Audit:
   https://developers.tiktok.com/application/content-posting-api
7. Nach dem Audit: Production-Schlüssel in `.env`, TikTok mit dem Kanal
   verbinden.

---

## Verbinden und Status (seit 20.11.2026)

Unter **Einstellungen → Verbindungen** steht je Plattform, ob sie verbunden
ist, mit welchem Konto (nur TikTok; YouTube nennt es mit `youtube.upload`
nicht), seit wann, bis wann die Anmeldung gilt und wann zuletzt geprüft
wurde. Daneben **Verbinden / Neu verbinden**, **Prüfen** und **Trennen**.

- **Prüfen** erneuert den Zugang wirklich bei der Plattform. Genau das
  scheitert, wenn die Anmeldung abgelaufen oder widerrufen ist. Der Status
  ohne Prüfen kommt nur aus `.zugang/<plattform>.json` und dem Autopiloten.
- **Gilt bis** ist bei YouTube nur gesetzt, solange die Google-App im
  Testmodus ist (sieben Tage, `refresh_token_expires_in`). Zwei Tage vorher
  steht „läuft bald ab". Gespeichert wird es erst bei der nächsten Anmeldung
  bzw. Erneuerung — ältere Tokendateien haben den Wert nicht.
- **Verbinden nur am Mac unter `http://127.0.0.1:8765`.** Nur dieser Rückweg
  ist bei Google und TikTok eingetragen; unter einer anderen Adresse (Handy,
  `localhost`) warnt die Seite.

## Was der Knopf tut

Für YouTube, wenn angehakt:

1. Zugang prüfen, abgelaufene Tokens erneuern.
2. `short.mp4` hochladen — mit Titel, Beschreibung und Hashtags aus
   `metadata.yaml`, also genau dem, was unter „Zum Hochladen" steht.
3. Das KI-Kennzeichen setzen (`containsSyntheticMedia` bei YouTube,
   `is_aigc` bei TikTok), solange `upload.ki_kennzeichnung` an ist.
4. Sofort in `state.json` vermerken, mit Video-ID und der Sichtbarkeit, die
   die Plattform **meldet** — nicht der bestellten.

Scheitert TikTok nach einem gelungenen YouTube-Upload, bleibt YouTube
vermerkt. Ein zweiter Klick lädt nur TikTok nach. Das Häkchen „auch wo schon
hochgeladen" erzwingt einen zweiten Upload — also ein Duplikat — und erscheint
nur, wenn schon etwas hochgeladen ist.

**Planen (seit 05.11.2026).** Ist „YouTube planen für“ angehakt, lädt der
Knopf das Video privat hoch, mit `publishAt` als Startzeit. YouTube schaltet es
dann selbst frei. Vorbelegt ist das Feld mit `upload.youtube_planen_uhrzeit`:
heute, oder morgen, wenn die Uhrzeit keine Viertelstunde mehr entfernt ist.
Vermerkt wird der Upload als live, mit der Startzeit als „seit“; bis dahin
steht neben dem Haken „geplant, geht am … online“. Meldet YouTube die
Startzeit nicht zurück, steht er als privat da — dann in YouTube Studio
nachsehen. Nicht live erprobt.

**Was nicht mitgeht:** die Untertitel als Datei (`subtitles.srt`) — sie sind
ohnehin eingebrannt — und das Vorschaubild (`thumbnail.png`).

Das Vorschaubild fehlt mit Absicht. YouTube nimmt bei Shorts über die API
kein eigenes Bild an: Eigene Shorts-Vorschaubilder gibt es seit Juli 2026 nur
für Kanäle im Partnerprogramm und nur in YouTube Studio, und laut Googles
Fehlerverfolgung meldet der Aufruf bei Shorts Erfolg, ohne zu wirken. Einen
Hinweis, welches Standbild YouTube nehmen soll, gibt es in der API nicht.
TikTok nimmt ohne Angabe das erste Bild des Videos als Titelbild
(`video_cover_timestamp_ms`) — und dort steht bei diesem Kanal ohnehin der
Satz vom Vorschaubild (`branding.erstbild_text_s`).

Die Zugangs-Tokens liegen unter `.zugang/` im Projektstamm, außerhalb des Git
und nur für deinen Nutzer lesbar. Wer sie hat, kann auf dem Kanal
veröffentlichen. „Trennen" in der Oberfläche löscht sie.

---

## Einstellungen in `style.yaml`

| Schlüssel | Wirkung |
|---|---|
| `upload.plattformen` | Welche Plattformen die Oberfläche anbietet. Derzeit `[youtube]`; zum Testen `[youtube, tiktok]` |
| `upload.youtube_sichtbarkeit` | `public`, `unlisted` oder `private` |
| `upload.youtube_kategorie` | `25` Nachrichten & Politik, `22` Menschen & Blogs |
| `upload.selbst_fuer_kinder` | YouTubes Pflichtangabe „für Kinder gemacht" |
| `upload.ki_kennzeichnung` | Das KI-Kennzeichen auf beiden Plattformen |
| `upload.youtube_titel_hashtags` | Hashtags, die hinten an den YouTube-Titel kommen |
| `upload.youtube_planen_uhrzeit` | Vorbelegung für „YouTube planen für“; leer heißt sofort |

---

## Beim ersten echten Lauf prüfen

Das sind die Stellen, an denen die Nachbildung in den Tests von der
Wirklichkeit abweichen könnte:

- **Geplanter Upload.** Ob YouTube `publishAt` bei diesem Google-Projekt
  annimmt und in der Antwort zurückmeldet, und ob das Video zur Zeit
  tatsächlich online geht. Beim ersten Mal in YouTube Studio unter „Inhalte“
  nachsehen: Dort sollte „Geplant“ mit der Uhrzeit stehen.

- ~~**YouTube-Rückweg mit Pfad.**~~ Geklärt am 24.09.2026: Google nimmt
  `http://127.0.0.1:8765/verbinden/youtube/zurueck` an, Verbinden und Upload
  liefen beim ersten Versuch durch.
- ~~**Welche Sichtbarkeit YouTube ohne Audit meldet.**~~ Geklärt am
  01.10.2026: Der erste Upload über den Knopf (Housing First) meldete `public`
  und steht in YouTube Studio tatsächlich als öffentlich — trotz ungeprüftem
  Google-Projekt.
- ~~**TikToks Beitragsnummer bei `SELF_ONLY`.**~~ Geklärt am 29.09.2026:
  gibt es nicht, verlinkt wird das Profil.
- **Hashtags in TikToks Bildunterschrift.** Sie stehen als Text am Ende. Ob
  TikTok sie als Hashtags erkennt, im Testkonto am Beitrag nachsehen.

Was davon anders ausfällt, gehört als Befund in `projektstand.md`.
