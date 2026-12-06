"""Separate staged Search Console report credentials from write-capable access."""
READONLY_SCOPE = 'https://www.googleapis.com/auth/webmasters.readonly'
REPORT_SECRET_NAMES = ('SCM_GSC_REPORT_CLIENT_ID', 'SCM_GSC_REPORT_CLIENT_SECRET',
                       'SCM_GSC_REPORT_REFRESH_TOKEN')
LEGACY_SECRET_NAMES = ('SCM_WM_GOOGLE_CLIENT_ID', 'SCM_WM_GOOGLE_CLIENT_SECRET',
                       'SCM_WM_GOOGLE_REFRESH_TOKEN')
DIAGNOSTIC_SELECTOR = 'SCM_GSC_DIAGNOSE_REPORT_CREDENTIALS'


def diagnostic_credentials(env):
    """Select one complete group only; never combine new and legacy values.

    Missing new credentials stay missing instead of silently using an older,
    potentially write-capable grant. Only the owner-dispatched diagnostic uses
    this selector; ordinary reports are not switched by provisioning the keys.
    """
    selection = env.get(DIAGNOSTIC_SELECTOR, '')
    if selection == 'true':
        source, names = 'report_only', REPORT_SECRET_NAMES
    elif selection in ('', 'false'):
        source, names = 'legacy', LEGACY_SECRET_NAMES
    else:
        return 'invalid_selection', ('', '', '')
    return source, tuple(env.get(name, '') for name in names)
