/* Supabase public client config (anon key is safe to ship in the page).
   Project: scm-community (eu-north-1). The anon JWT only grants what the
   RLS policies allow: published comments for readers, pending inserts,
   owner-only kanban/moderation behind Supabase Auth. */
window.SCM_SUPABASE = {
  url: 'https://wutccqywflfwqmjnjssi.supabase.co',
  anonKey: 'eyJhbGciOiJIUzI1NiIsInR5cCI6IkpXVCJ9.eyJpc3MiOiJzdXBhYmFzZSIsInJlZiI6Ind1dGNjcXl3Zmxmd3Ftam5qc3NpIiwicm9sZSI6ImFub24iLCJpYXQiOjE3OTczNjEwMDEsImV4cCI6MjExMjkzNzAwMX0.gfbL63TRv6U7jLOJ4x8Y-TjUe6AsmLkE9YepW9D3HYA',
};
