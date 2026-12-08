/* Temporary analytics pause for this version of the site.
 * This file deliberately does not load vendors, show a consent prompt, or
 * read or write the old choice. Old tabs and cached versions may still run.
 * Restart requires a separately reviewed consent flow and fresh choice; do
 * not simply restore the previous loader or reuse its stored permission. */
'use strict';
