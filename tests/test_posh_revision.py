import unittest
from app import posh_reference


class ChatRevision(unittest.TestCase):
    def test_yes_carries_the_confirmed_change(self):
        messages = [
            {'role': 'user', 'text': 'Gebruik de auto-selfie en het zolderbureau.'},
            {'role': 'assistant', 'text': 'Wil je dat ik de reel opnieuw opzet met die twee clips?'},
            {'role': 'user', 'text': 'Ja'},
        ]
        self.assertIn('auto-selfie', posh_reference.confirmed_revision(messages))
        self.assertIn('opnieuw opzet', posh_reference.confirmed_revision(messages))

    def test_discussion_is_not_an_edit(self):
        messages = [
            {'role': 'user', 'text': 'Wat vind je?'},
            {'role': 'assistant', 'text': 'Wil je meer feedback?'},
            {'role': 'user', 'text': 'Ja'},
        ]
        self.assertIsNone(posh_reference.confirmed_revision(messages))

    def test_status_reads_actual_job_not_a_promise(self):
        messages = [
            {'role': 'assistant', 'text': 'Ik start de bewerking.'},
            {'role': 'user', 'text': 'Klaar?'},
        ]
        item = {'id': 'post', 'status': 'ready'}
        self.assertIn('geen nieuwe bewerking gestart', posh_reference.revision_status(messages, item))
        self.assertIn('wachtrij', posh_reference.revision_status(messages, dict(item, status='queued')))
        self.assertIn('mislukt', posh_reference.revision_status(messages, dict(item, status='error')))
        messages[0]['cards'] = [{'item_id': 'post', 'payload': {'mode': 'revision'}}]
        self.assertIn('klaar', posh_reference.revision_status(messages, item))


if __name__ == '__main__':
    unittest.main()
