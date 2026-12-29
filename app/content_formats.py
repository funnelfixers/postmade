"""Story structures independent of the output medium and visual style."""
STRUCTURES = {
    'long_term_challenge': ('Long-term Challenges',
        'Follow one goal across weeks or months. Open with the goal and current checkpoint, show one real attempt or setback, then the next step. Only use confirmed dates, counts and progress.'),
    'show_dont_tell': ("Show, Don't Tell",
        'Show a visible outcome, then the action that produced it and the result in use. Match each step to real footage or a slide. Request missing proof in the reel shotlist instead of substituting generic shots.'),
    'checklist': ('The Checklist',
        'Name one task and break it into a short ordered checklist. Use one checkable action per beat or slide, starting with a verb. End with a clear way to check completion.'),
    'expectation_reality': ('Expectation vs Reality',
        'Pair the polished expectation with the real behind-the-scenes moment for the same situation. Use matching labels and adjacent shots or slides. Keep the contrast honest and specific.'),
    'productivity_tips': ('Productivity Tips',
        'Start with one bottleneck. Show a practical routine, tool or shortcut in context, how to try it and when to use it. Give one action per beat or slide. Never invent time saved.'),
}

GUIDE = ('For a selected Content format or a matching explicit request, set content_format to its key, '
         'apply it to the hook and brief and give an ordered slide_outline for carousels. Otherwise leave it empty. '
         'Respect the selected output medium and visual style. Preserve exact copy requests.\n' +
         '\n'.join(f'{key} ({label}): {rule}' for key, (label, rule) in STRUCTURES.items()))


def selected(text):
    for key, (label, _) in STRUCTURES.items():
        if f'(Content format: {label}.)' in text.splitlines():
            return key
