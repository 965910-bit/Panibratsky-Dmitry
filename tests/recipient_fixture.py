"""Synthetic, in-memory recipient policy for offline tests only."""
import report_recipient


def synthetic_policy(token, chat, *, sensitive=True, demand=True):
    run_id = '9876543'
    return {'version': 1, 'test_run_id': run_id,
            'binding': report_recipient.recipient_binding(token, chat, run_id),
            'sensitive': sensitive, 'demand': demand}
