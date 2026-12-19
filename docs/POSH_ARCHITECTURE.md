# Posh — Personal Content OS
**Phase 1 / architecture baseline · 2026-12-19**

Positioning: **Meet Posh, your personal Head of Content.** Postmade is a visual-content operating system for creators and founders, not a generic chatbot or video editor. Posh helps transform real work and life into original, high-quality content.

## Product decisions

- Chat is the default Home. A single composer accepts text, recorded voice, an Instagram reference URL and, later, selected files/footage. Voice recording must preserve existing draft/offline capture behavior. Chat replies follow the user's language; published copy follows Brand DNA or an explicit language request. Exact voice-over scripts stay verbatim.
- Keep the existing dark/lime visual identity. Discover, Studio, Planning and Media remain available as direct workspaces. Brain (Brand DNA + Knowledge Bank + Memory) and Insights are reachable from navigation/settings; do not make six new screens for Phase 2. On phone: Ask Posh + primary tabs, secondary destinations in a compact menu. No imitation of another product interface.
- A conversational request can produce a response, a question or an interactive proposal. A proposal is not an executed job. Posh asks only for genuinely missing facts or consequential choices.
- Never manufacture life events, quotes, business metrics or trending-source evidence. References supply structural inspiration; original voice and creator-owned footage supply the story.
- The creator remains in control. No external publication, destructive operations, brand changes or private-note sharing from unconfirmed model output. At present Postmade schedules reminders internally and shares through Instagram; do not claim auto-publishing.

## Existing implementation audit (main)

The app is FastAPI + static HTML/CSS/JavaScript, a single-user workspace, SQLite JSON documents on the Railway data volume, existing media storage and queue workers. Preserve it; do not introduce a second stack/DB or agent framework.

| Existing source | Capability reused by Posh |
|---|---|
| app/partner.py + /api/partner/{ask,ideas,today,make} | Story clarification, braindump to ideas, daily suggestions |
| app/planner.py + app/voice.py | Brand context, personal writing style, learn from corrections, plan visual content |
| app/knowledge.py + app/memory.py | Opt-in dated source notes and approved lasting facts; pending memories remain pending |
| app/brand_dna.py + app/strategy.py | Content positioning, target pillar balance, recommendation priorities |
| app/media.py + app/planner.py | Clip metadata already includes description, tags, segments, framing, people, lighting; dedup and clip-use history already exist |
| app/inspo.py + app/viral.py + app/sounds.py | Current niche reference research, outliers, sound library |
| app/main.py /api/items + app/jobs.py | Validated creation, queue, render, versioning, retry and feedback; keep source-of-truth item IDs |
| app/engine/render.py + app/static/editor.js | Rendering, timeline and previews |
| /api/items/{id}/{schedule,posted} + app/results.py | Manual scheduling/publishing bookkeeping + own performance analysis |

## Architecture

    Chat / mic / contextual entry
                |
    Authenticated Posh controller
                |
    Conversation store + bounded thread context
                |
    Brand/knowledge/voice context + read-only domain lookups
                |
    Model proposes structured response/action (untrusted)
                |
    Server validates intent, IDs, options and confirmation
                |
    Existing domain services and item queue
                |
    Status/content cards updated using authoritative item state

The model is never a database writer. The server owns validation, actions, time, identity, job status and final URLs. Reuse the current configured AI provider and existing usage tracking; add a separate configurable chat model only if needed. No new API key or provider needed for the initial version. Use the existing transcription endpoint for voice rather than adding realtime audio infrastructure.

### Phase 1 implemented foundation

`app/posh.py` adds a new `posh_threads` document collection via the existing store. It is not imported by the app yet and cannot alter the live workflow.
- Threads persist user + assistant turns with stable idempotent turn keys.
- Bounded recent history for model context (14 messages / 18,000 characters); full transcript retained up to 250 messages per thread. Start a new conversation after that cap, rather than silently deleting history.
- Only a valid Studio item ID or library clip ID may be attached; item version is pinned and checked again before use.
- Context delegates to the existing writer (Brand DNA, approved notes, saved memories, voice, privacy exclusions, results). No automatic ingestion of chat history into personal memory.
- Single-process write serialization matches the existing deployment design. If moving to multiple workers or users, replace with transactional writes and explicit workspace IDs before deployment.
- No network calls, background jobs, routes, UI, production configuration or publication changes in Phase 1.

### Phase 2+3 (thin, implemented 2026-12-19)

Built as one small step so the first chat can already act. Behind the `POSH=1` environment variable (default off: every /api/posh route returns 404 and Home stays the classic Create screen).
- `app/posh_ai.py`: one turn = brand/voice/notes context + ready library videos (newest 60, with use counts) + recent posts + today's cached ideas + the conversation. The model returns a reply and 0-3 post cards; cards are validated server-side (format, real ready videos only, max 12 clips, server ids).
- Routes in `app/main.py`: threads list/create/get/delete, `turns` (idempotent per turn_id; failed turn stays pending, retry or `cancel`), `cards/{id}/create` (creates one normal `make` item via the existing create job, once; stale clips -> 409).
- Frontend `app/static/posh.js` + `posh.css`: chat Home, voice via the existing recorder, cards with clip thumbnails and live item status, conversation list with delete, link to the classic Create screen. Model spend per conversation shown under the chat.
- Not yet: contextual Ask Posh from Studio/editor (selection is supported by the API), storyboard, scheduling actions, proactive briefings.

### Phase 2 API contract (original plan)

All endpoints under the existing authenticated /api guard. JSON responses with Cache-Control: no-store; maximum input length and explicit validation. Never return credentials, absolute storage paths or hidden/private note collections in chat cards.

- GET /api/posh/threads -> thread summaries, ordered by last activity.
- POST /api/posh/threads -> create thread, title optional.
- GET /api/posh/threads/{id} -> saved chronological messages and proposals.
- POST /api/posh/threads/{id}/turns -> {turn_id, text, selection?}; stable client turn_id on retry. Do not start a parallel turn while one is pending.
- A turn response returns assistant text plus zero or more server-validated cards.
- Provider timeout: keep user's text and stable turn ID; show retry of that turn or allow explicit cancellation (record a cancellation state, never invent a reply). Retry may not duplicate a render, memory entry or schedule.
- Add an explicit history deletion UI/API; confirm deletion. Do not expose arbitrary system/developer roles from clients.
- Persist completed messages. Stream or incrementally display text if practical; generation progress comes from real server state. Use accessible loading/cancel/error states; do not fabricate progress percentages.

### Structured cards (phase 2/3/4)

Server-owned schema (model output is only a proposal; reject unknown card types/actions, normalize sizes and IDs).

    message: { id, turn_id, role, text, selection?, cards: [] }
    card: { id, type, title, payload, status, actions: [] }
    action: { id, type, label, requires_confirmation, expected_version? }

Card types: idea, concept, footage_selection, trend, sound, item, storyboard, schedule_proposal, insight, memory_suggestion, error.
State: proposed -> confirmed -> queued/working -> ready or failed. Distinguish a render-ready item from creator approval for publication. Store proposal and execution state server-side; never trust a client-edited payload. Use exact source item/clip IDs and version. Job cards reference the existing item record; do not copy video files or create fake media URLs.

### Capability registry (phase 3)

Keep a small named allowlist. Extract reusable validation/service functions from endpoints when required instead of duplicating job construction or calling internal HTTP routes with credentials.

| Read / propose (can call when relevant) | Explicit action confirmation |
|---|---|
| Today ideas, strategy, approved context | Save a concept or approved persistent fact |
| Search existing footage by tags, metadata and usage | Create/render a selected brief or storyboard |
| Cached discovery and fresh viral/sound search with cost notice when paid fetch required | Revise current item (version pinned), render or retry |
| List content/status and summarize saved results, with last-refresh time | Schedule an item at exact local date/time; no API posting |

For clear creator instructions, present a single confirmable action; don't ask redundant questions. The Create draft / Approve & render button is the confirmation. External posting always requires separate handoff/approval. Deletion, privacy settings and credentials stay outside the model's action surface. Every mutating action gets a stable server operation ID tied to the proposal; replays return the original result, with post/queue persistence checked before enqueue. Do not automatically retry ambiguous side effects.

## UX specification

### Home / Ask Posh
- On first open, a compact greeting and 4 starter actions: What should I post?, Create a reel, Document my day, Find inspiration.
- On subsequent opens show most recent thread, pending render and 1–3 existing daily suggestions; no artificial scrolling past a huge logo.
- Persistent bottom composer on mobile (keyboard + safe areas), microphone, attachment/reference button, send. New conversation and history accessible without leaving chat.
- No format / pillar / audio / visual dropdowns in the default path. They appear in the proposal when relevant or via advanced editing.
- User input survives refresh and transient connectivity failure; retain existing recorded-file recovery.
- Text or voice input should lead to the same conversation, not separate "create" modes.

### Example conversation
User: "I finally solved the issue that held up my build yesterday."
Posh: "What was the issue, and why was solving it important?"
User: "The processing queue got stuck. I made the upload independent."
Posh: card with a real hook, 15-second reel proposal, suggested matching library IDs and sound mood, with **Create draft**.
User: "Use yesterday's clips, no zoom, bigger text."
Posh: updated proposal (not a new disconnected reel). Confirm -> queue -> item card -> preview / Edit / Share.

### Contextual interfaces
In Studio or editor, Ask Posh opens the same chat with the current item/version attached; in Media, attach the chosen clip. Show scope chip and allow removal. The client includes the still-active scope with each user turn; the server revalidates it. If changed since selection, ask to reopen latest version. Keep manual timeline and picker for precise edits.

### Brain and privacy
Existing Brand DNA / Knowledge Bank / Memory remain canonical. A chat is conversation history, not public content permission. Dated notes are private by default and must be explicitly opted in before reuse. Only saved memories are eligible. Never use privacy-excluded facts indirectly. New suggestions are pending until approved. User must be able to remove history and revoke prior note use. Do not use chat from other threads by default. Keep no private brand values or actual media in source control.

### Media
Expose fast search over existing analyst tags/description, filters for video/photo, category, people (private by default where applicable), recency, usage and favorites. Reuse existing reel_history and duplicate detection, not a parallel analysis system. Include video preview and manual selection alongside automated matches. Preserve original 4K source objects; generate proxies/thumbnails for interaction.

### Storyboard (phase 4)
Extract a planning-only step from creation; reuse the existing planner and plan schema. Only start final export after approval (optional fast-create bypass). Cards show 9:16 previews, scenes/hook/text, footage swaps, timing, audio choice and visual style. Persist the plan version. Keep item ID stable on adjustment; render only on request. Enforce existing safe zones, clear typography, creator-selected pan/zoom behavior and output specifications. Use existing worker quality diagnostics; if freeze or failed cuts detected, attempt at most one bounded repair before asking user. No automatic endless billed retry. Block "Ready to post" while a critical check is unresolved.

### Studio / Planning / Insights
Separate content kind from workflow state: Ideas (concepts), In progress (queued/working/rendering/error), Ready to review (render ready), Ready to post (creator approved), Scheduled (internal plan), Published (manually confirmed). Do not mark an item posted from export alone. Archived is independent. Add search/sort where needed. Planning shows calendar/date and overdue drafts; Insights uses actual saved metrics, distinguishes unavailable metrics and displays freshness. Existing screen APIs remain working throughout migration.

## Rollout and tests

1. Phase 1 (this change): isolated design + backend foundation. Unit tests for persistence, ordering, idempotency, invalid role/ref, stale version, bounded context, reuse of writer. Production untouched.
2. Phase 2: authenticated chat endpoints + chat-first Home behind feature flag, legacy Make accessible. Test on staging with independent SQLite and storage. Validate mobile voice, reload, retry, English/Dutch and exact voice scripts. No publication.
3. Phase 3: connect the existing capabilities one by one via typed proposal/confirmation adapters. Test duplicate requests, stale selections, failed jobs, missing footage, private notes, provider timeout and budget. Never add duplicate business logic.
4. Phase 4: storyboard + quality repair and contextual editing; separate plan from render with version-safe revisions.
5. Phase 5: use cached daily ideas and existing results to deliver proactive briefings, then optional scheduled background workflows. Avoid duplicate scans; opt-in preferences, rate/cost caps and clear freshness. Assess real Instagram metrics before claiming performance improvement.

Release gate: existing test suite plus new tests pass, staging acceptance on mobile + desktop, auth/privacy and rollback verified, old Make workflow intact. Feature flag defaults off until tested. No production deploy from this branch. Existing data, master media and outputs unchanged. Promote only after a successful staging review; rollback via flag or previous deploy, no destructive schema migration.
