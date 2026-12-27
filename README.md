# Postmade Studio

Raoul's content app: speak an idea or drop Instagram links, get a concept or a finished reel/carousel in his house style (Kodak Portra look, subtle Noto Serif Condensed text with one lime accent, text centred unless a face is behind it), edit the texts, then plan it and share it to the Instagram app.

## Railway variables
| Variable | What |
|---|---|
| `APP_PASSWORD` | Login password for the app |
| `ANTHROPIC_API_KEY` | Writing, planning and reading frames (Claude) |
| `OPENAI_API_KEY` | Voice to text (Whisper) |
| `APIFY_TOKEN` | Fetching Instagram example posts |
| `BRAND_JSON` | Brand profile used on first start (kept out of the repo). Edit it later in the app under Merk |
| `SEARCH_MODEL` | optional, default `claude-haiku-5-5`: turns a clip search into the words the library uses |
| `CLAUDE_MODEL` | optional, default `claude-sonnet-5-5` |

A volume must be mounted at `/data` (library, renders, database).

## How it works
- **Maak**: record or type, add Instagram links. Concept = saved idea. Maken = reel/carousel, links are inspiration. Precies namaken = every link remade shot for shot with your story.
- **Content**: preview, edit texts (one line per line, `*lime*`), position per block, size, feedback by voice, caption + hashtags.
- **Planning**: your own content calendar. Posting is done in the Instagram app (no API posting): share sheet + caption on the clipboard, add the sound and schedule in Instagram.
- **Library**: upload photos/videos from your phone; each clip is analysed (what happens, good/bad parts) so plans pick the right footage.
