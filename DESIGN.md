---
version: alpha
name: Postmade
description: "App interface of Postmade: a warm off-white canvas, quiet white cards, near-black primary actions, editorial serif headings and neutral sans-serif UI. Light by default, dark as an option. Covers the app chrome only, never the reels and carousels it makes."
colors:
  canvas: "#F7F5F0"
  canvas-dot: "#E9E4DA"
  surface: "#FFFFFF"
  surface-soft: "#F0EDE7"
  hairline: "#E4E0D7"
  ink: "#171714"
  ink-body: "#24231F"
  ink-soft: "#49473F"
  ink-muted: "#69665E"
  primary: "#171714"
  on-primary: "#FFFFFF"
  highlight: "#F5E5A1"
  activity: "#8B7CF6"
  success: "#2FA36B"
  danger: "#D9342B"
  recording: "#FF453A"
colors-dark:
  canvas: "#181816"
  canvas-dot: "#2B2A26"
  surface: "#23221F"
  surface-soft: "#302E29"
  hairline: "#393730"
  ink: "#F7F5F0"
  ink-muted: "#A8A49A"
  primary: "#F7F5F0"
  on-primary: "#181816"
typography:
  family: "Helvetica Neue (system), with self-hosted Inter fallback"
  display-family: "EB Garamond (self-hosted)"
  greeting: { fontSize: "clamp(35px, 8.8vw, 48px)", fontWeight: 400, lineHeight: 1.02, letterSpacing: "-0.025em" }
  title: { fontSize: "clamp(34px, 8.5vw, 46px)", fontWeight: 400, letterSpacing: "-0.028em" }
  card-title: { fontSize: 14.5px, fontWeight: 600, letterSpacing: "-0.02em" }
  body: { fontSize: 16px, fontWeight: 400, lineHeight: 1.45 }
  caption: { fontSize: 13px, fontWeight: 400 }
rounded: { picture: 12px, card: 18px, composer: 22px, nav: 26px, pill: 999px }
elevation:
  lift: "0 1px 2px rgba(15,15,20,.05), 0 6px 20px rgba(15,15,20,.06)"
  float: "0 2px 4px rgba(15,15,20,.05), 0 14px 40px rgba(15,15,20,.12)"
---

# Postmade design

Read this before changing any screen. The values live in `app/static/look.css` (tokens and shared shapes) and `app/static/posh.css` (Home). Change a token there and here together.

## Overview
Calm and light, like cards laid on a desk. The person's own footage is the only strong colour. Phone first: every screen is designed at 390 px, then gets a floating sidebar from 900 px.

The assistant is called **Cue**, everywhere in the app. Code still uses the old names `posh` and `pim`.

## Colors
- White cards on the warm off-white canvas. Warm grey (`surface-soft`) is for things on a white card: inputs, chips, secondary buttons.
- Near-black is the only action colour. One black primary button per view.
- Butter yellow is a restrained highlight in the app chrome; media preview and editor retain their existing content-specific colors. Never a primary action.
- Violet is a small "something is happening" dot. Red is for recording, errors and deleting.

## Typography
EB Garamond regular for the main screen titles and greeting; Helvetica Neue for body, controls, navigation, and compact labels, with self-hosted Inter as the fallback. Body uses 400, buttons and navigation 500, and text-based brand labels 700; retain the existing graphic wordmark. Existing content and editor font choices are preserved. Sentence case.

## Layout
- Home is Cue's chat, still empty: a greeting, the composer at the bottom and one quiet "No idea yet?". No blocks with ideas, trends, numbers or steps: Cue brings those up in the conversation. Daily Reel lives in Planning.
- React to an earlier message in Cue's chat: pull it to the left and let go (one script or proposal card can be pulled by itself); with a mouse an arrow shows next to it. What he reacts to stands above the input with a cross, and above his own message afterwards; tapping it goes back to the original. Right is always the menu.
- Phone: a fixed bar at the bottom with four icons and no words: New chat, Studio, Discover, Media. A dot on Studio means something is being made. Planning stays top right. The menu button top left opens a panel with the rest: Planning, Knowledge, the chats and Brand & settings at the bottom. A chat has the name and picture of its post, sorted under Pinned, Today, This week and Earlier; holding it gives Pin, Rename and Delete. Swiping right anywhere brings the panel in, swiping left closes it; a screen with a back arrow goes back first and the full-screen editors keep their own gestures. No folders. From 900 px the panel is a fixed sidebar with all screens and there is no bar.
- 18 px side margins on the phone. Rows that scroll sideways run to the screen edge.

## Elevation
No outlines. `lift` for cards and chips, `float` for the composer and the navigation. Dark mode swaps shadows for a 1 px ring.

## Components
- **Composer**: on Home text on top, then the choices (Format, Style, Footage, Sound, number of posts), then microphone and a black Create. A choice shows its value on the chip; nothing chosen means Cue decides. A style that needs something from him (his video, his voice, a photo) asks for it right there, above the choices; there is no separate options screen. In a conversation only text and microphone or send.
- **Day in my life** (Style): no card in between. Create takes the videos uploaded today (or the last batch), unless he picked clips under Footage. Clips of different days become one day, by the time on the clock. **My week** is the same form for the last seven days: the day instead of the time per moment, and "week 3 of 13" with his goal as the title. Goal and dates are asked once, right in the composer, and the week counts itself. Its on-screen type is fixed: serif headings in the brand accent, bold sans rows in white.
- **Teleprompter** (Style > Talking head): full screen and dark like the editors. The script step has one quiet row for a reel to follow, a microphone, and after writing three first sentences to pick from. The words sit at the top, right under the camera, white on a dark fade; the line to read is the second one. While recording only the pace, the text size and stop are on screen.
- **Ready screen**: the result, the sound on one line (name, start moment, Change; a tap unfolds save, copy and Instagram), Share (the one black button), under it Edit and Continue with Cue (back to the chat the post came from, with that post as the subject; not there when it has no chat), the caption with three buttons (Copy, Rewrite, Speak) and nothing under it unless something is wrong, one line to ask Cue for a change. Everything else goes under More, which starts closed. Once he made other openings of a reel, their test (the versions, their numbers, the verdict) stands above the caption.
- **Clip picker**: search on top (what the clips show, Dutch or English). When replacing a clip, Best matches come first, then everything, newest first; clips already in the post say In use. Everywhere else the order is that of Photos: newest at the bottom.
- **Autopilot** (top of Planning): every weekday has a purpose he picks (outlier, lesson, demo, my week or no post), and each posting day gets one card of that kind. A card has one black button, for the one thing he does next: Approve, then film or upload, then Review reel. Change opens a sheet: tell Cue (text or voice) or edit the words himself. A violet dot on the Planning icon means a card waits for his yes.
- **Selected chip**: black fill. **Segmented control**: grey track, white thumb.
- **Comments** (menu panel): one card per open comment with who, when and the post, the comment, Cue's draft in a text field, and Reply (black) and Skip. What only he can answer stands under the draft. Nothing is sent without Reply.
- **Settings**: short grouped rows that open their own screen.

## Do
- Reuse the tokens, and check every change in light and dark.
- Show real thumbnails and real numbers; use the Postmade mark when there is no picture.
- Keep tap targets at 40 px or more and respect reduced motion.

## Don't
- No borders around cards, no gradients, no second accent colour, no confetti.
- No light editor: the reel and carousel editors, the reveal and the viewer stay dark so footage reads correctly.
- Never apply these rules to exported posts. Those follow the brand look and font in Brand & settings.
