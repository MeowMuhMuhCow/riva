# Lizenzen und Urheberrechtsnachweise – DSA 3: Schatten über Riva (Browser-Edition)

Dieses Projekt (die **Browser-/WebAssembly-Portierung** von *Das Schwarze Auge: Schatten über Riva*, Deutsche CD-Version V1.12) beinhaltet quelloffene Portierungs-, Plattform- und Drittbibliotheken.

---

## 1. Hauptprojekt & C/C++-Rekonstruktion

- **Schatten über Riva – 1:1 C/C++-Rekonstruktion & SDL2/WebAssembly-Portierung**
  - **Grundlage:** 576 rekonstruierte C++-Einheiten (`Nativ/src/cpp/*_P1.CPP`) für die deutsche CD-Version V1.12 (1997), gekoppelt mit einer plattformunabhängigen SDL2-/Emscripten-Laufzeitschicht (`Nativ/platform/`).
  - **DGROUP-Trennung:** Das erzeugte WebAssembly-Modul enthält **0 Originalbytes** aus `RIVA.EXE`; das Datensegment `DGROUP` liegt uninitialisiert in `.bss` und wird erst zur Laufzeit im Browser aus der vom Nutzer bereitgestellten `RIVA.EXE` geladen.

- **MobileEyes / Nordlandtrilogie-Browser-Architektur**
  - **Vorbild:** Gero Ohrner (`Kerygma83`, <https://github.com/Kerygma83/mobile-eyes>, GPL v3) sowie die Browser-Editionen von *Die Schicksalsklinge* und *Sternenschweif* (IndexedDB-Spieldatenhaltung, IDBFS-Spielstandssicherung, 4:3-Bühne, Live-Probenlog).

---

## 2. Eingebundene Drittbibliotheken

### 2.1 `BRender` (`Nativ/platform/riva_3d_brender.cpp`)
- **Version:** Argonaut BRender v1.1.2 (1995, Open-Source-Freigabe 2022)
- **Urheber:** Argonaut Software Ltd. / Foone Turing / Zane (`March 2022 MIT Release`)
- **Lizenz:** MIT-Lizenz
- **Verwendung:** Software-3D-Rendering für die 3D-Stadt Riva, die Kanalisation, die Zwergenbinge und alle 3D-Dungeons.

### 2.2 `fflate` (`Browser/src_web/fflate.min.js`, `Browser/dist/fflate.min.js`)
- **Version:** 0.8.3
- **Autor:** Arjun Barrett (`101arrowz`)
- **Repository:** <https://github.com/101arrowz/fflate>
- **Lizenz:** MIT-Lizenz
- **Verwendung:** Entpacken von ZIP-Archiven bei der Spieldaten-Ablage sowie Packen/Entpacken beim Spielstand-Export und -Import im Browser.

### 2.3 `stb_vorbis` (`Nativ/third_party/stb_vorbis/stb_vorbis.c`)
- **Autor:** Sean Barrett
- **Repository:** <https://github.com/nothings/stb>
- **Lizenz:** Public Domain / MIT-Lizenz (Dual-licensed)
- **Verwendung:** Stückweises Streaming-Dekodieren (`stb_vorbis_open_memory` + `stb_vorbis_get_samples_short_interleaved`) der CD-Musikstücke (`MUSIC/Track02.ogg` … `Track18.ogg`) in den 65.536-Frames-Stereo-Ringpuffer.

### 2.4 Emscripten SDK & SDL2-Port (`-sUSE_SDL=2`)
- **Emscripten Runtime:** MIT-Lizenz / University of Illinois/NCSA Open Source License (<https://github.com/emscripten-core/emscripten>)
- **SDL2 (Simple DirectMedia Layer 2):** zlib-Lizenz (<https://www.libsdl.org/>)
- **Verwendung:** 320×200-VGA- und 640×480-SVGA-Canvas-Ausgabe, Maus-/Tastatureingabe, WebAudio-Ausgabe (`want.samples = 4096`) und Dateisystem (`MEMFS` + `IDBFS`).

---

## 3. Hinweis zu den Original-Spieldaten

**Weder im Quellverzeichnis noch in `Browser/dist/` oder `Browser/pages/` sind urheberrechtlich geschützte Original-Spieldaten (`RIVA.EXE`, `RIVA.ALF`, `DUNGEON.ALF`, `SEQS.ALF`, `SPEX.ALF`, `RAW*.ALF`, `game.gog`, `.SMK`-Videos, `.OGG`-Tracks usw.) enthalten.**
Alle Spieldateien werden vom Nutzer aus seiner eigenen legalen Installation (z. B. GOG *Realms of Arkania 3 – Shadows over Riva* deutsche Version oder Original-CD) ausschließlich lokal im eigenen Browser gelesen (IndexedDB `riva-spieldaten`) und niemals hochgeladen.
