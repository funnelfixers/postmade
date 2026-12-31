# Meta Muse Custom Connector (first stage)
This is a scoped REST connector for the personal Meta Muse agent, not a public Muse API or a Meta login integration. It imports a draft to the existing Cue strategy chat. No renders, existing plans, Brand DNA changes, or Instagram actions are performed by this connector.

## Setup (staging first)
1. Enable Cue (POSH=true). Set MUSE_CONNECTOR_TOKEN to a new random secret of at least 32 characters on the Postmade service. Never reuse the admin password or send the token in query strings or chat messages.
2. In Meta Muse, ask it to set up a Custom Connector for Postmade at your deployed HTTPS origin. Give it the routes below and enter the token only through Muse's secure credential setup. If that flow isn't available for your account, stop: do not share the token in chat.
3. Test GET /api/muse/context first. Confirm the returned timezone and available pillars and dates. Then test a single POST /api/muse/week-plan and find the new “Muse · YYYY-MM-DD” conversation in Cue. Save the week using the normal Cue review card if desired.
4. To revoke access, remove or rotate MUSE_CONNECTOR_TOKEN on the service. Until configured, both connector endpoints deny requests. Normal application routes retain their own authentication.

## Connector contract
Both endpoints require the header Authorization: Bearer <connector token>.
- GET /api/muse/context: returns today, timezone, formats, posts_per_week, goals, configured pillar/series names and occupied planned dates. It does not expose footage, personal chat history, credentials or Brand DNA text.
- POST /api/muse/week-plan: JSON body of at most 24 KB. Returns thread_id, card_id, status. Do not retry with a different payload and the same request_id. Existing scheduled dates cannot be used. The four slots must have distinct days (0–6), titles and valid pillars. Use one content_format from each of builder_meme, ai_showcase, building_in_public, lifestyle. All posts are reels. The request creates a reviewable card, not the saved calendar or a publication. 

Example body (replace start and pillar names using context):
```json
{"request_id":"muse-week-2027-01-04-v1","week_start":"2027-01-04","slots":[
{"day":0,"title":"Quick fix","content_format":"builder_meme","brief":"Film a reaction to a real coding moment","goal":"reach","pillar":"Building","hook":"Just one tiny fix","series":"","evidence":"Actual moment from this week","ask":"Record reaction"},
{"day":2,"title":"Postmade demo","content_format":"ai_showcase","brief":"Show a real voice-to-reel feature","goal":"trust","pillar":"Building","hook":"From a voice note to a reel","series":"","evidence":"Actual screen recording","ask":"Capture the feature"},
{"day":4,"title":"This week","content_format":"building_in_public","brief":"Explain a real change and why it matters","goal":"trust","pillar":"Building","hook":"One thing I learned","series":"","evidence":"Confirm a real change","ask":"Film explanation"},
{"day":6,"title":"Build online","content_format":"lifestyle","brief":"Contrast desk footage with an actual outdoor moment","goal":"connection","pillar":"Building","hook":"Build online. Live offline.","series":"","evidence":"Own footage","ask":"Film an outdoor clip"}
]}
```

Ask Muse to generate four ideas per week using its authorized Instagram metrics; distinguish measured performance from guesses. Avoid family content, new-business claims, launch dates and financial goals while those restrictions apply. Have it use only actual user-supplied facts and evidence rather than inventing personal events. The user must review before saving; there is no auto-publish. Scheduling of recurring tasks in Muse and compatibility with its specific account must be verified there.

Remaining stages: automated shotlists, footage matching, render queue, publishing packages, and recurring weekly import. They are not delivered by this connector alone.
