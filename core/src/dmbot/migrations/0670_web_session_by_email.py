"""0670_web_session_by_email

Which website sessions an email sign-in started (#5354), so the page can tell a person with no
remembered servers to sign in with Discord.
"""

from __future__ import annotations

# An email sign-in has no Discord token, so its server list is only what the account remembered
# from the last Discord sign-in (0652), and with none every campaign page says it can't find the
# campaign. `by_email` marks those sessions so `/me` can say so (`noServers`): a Discord session
# with an empty list is not told to sign in with Discord again. It widens nothing: the list and
# `manage` are as before. Existing sessions read false until they end.
SQL = """
    ALTER TABLE web_sessions ADD COLUMN by_email BOOLEAN NOT NULL DEFAULT false;
    """

ISOLATED_TABLES: tuple[str, ...] = ()

WEB_ROLE_FUNCTIONS: tuple[tuple[str, str], ...] = ()
