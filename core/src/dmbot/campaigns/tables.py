"""Every table that holds a campaign's rows, and where each one goes in a backup (#2552).

A campaign-keyed table that is in no backup section and on no written list is a campaign that
quietly loses data when it is restored or deleted. This module is the one list: `SECTION_TABLES`
says which tables each registered backup section carries, `NOT_IN_BACKUP` says why a table is left
out (with the decision it comes from), and `OWED_TO_BACKUP` is what #2552 still has to add. The
schema test fails when a table that belongs to a campaign, by a `campaign_id` or by a chain of
foreign keys to one that has it, is on none of them, and when a section does not mention a table it
claims. A backup is downloadable by anyone in the server, so nothing private goes into one.
"""

from __future__ import annotations

# Registered backup section name -> the tables it carries. The memory section's tables are read
# from the section itself by the test, so this list cannot drift from `memory/backup.py`.
SECTION_TABLES: dict[str, tuple[str, ...]] = {
    "dms": ("campaign_dms",),
    "confirmations": ("shared_confirmations",),
    "optional_rules": ("campaign_optional_rules",),
    "memory": (
        "memory_types",
        "memory_predicates",
        "memory_entities",
        "memory_rule_links",
        "memory_story_languages",  # an NPC's languages from the story (#4229)
        "memory_cultures",  # the campaign's named cultures (#4257 slice 3b)
        "memory_map_facts",  # a place's land, climate and who rules it (#4256)
        "memory_weather_notes",  # the weather already noted for a place (#4748)
        "memory_thread_parts",  # a story thread's parts (#4471)
        "memory_party_spans",  # who was in the party when (#4537)
        "memory_states",
        "memory_claims",
        "memory_aliases",
        "memory_relations",
        "memory_perspectives",
        "memory_alias_knowers",
        "memory_knowers",
        "memory_told",
        "memory_beliefs",
        "memory_evidence",
        "memory_thread_guesses",  # which mystery a table's guess is about (#4655)
        "memory_impressions",
        "memory_attitudes",
        "memory_corrections",
        "memory_flags",
        "character_sheets",
    ),
    "memory_importance": ("memory_importance",),  # PlotBot's importance ranks (#3172)
    "memory_roles": ("memory_role_codes", "memory_roles"),  # the story roles (#3172, item b)
    "pc_icons": ("pc_icons",),  # the icon chosen for each player character (#3621)
    "memory_deed_proposals": ("memory_deed_proposals",),  # deeds waiting for the DM (#3175)
    "memory_reveal_proposals": ("memory_reveal_proposals",),  # who learned what (#2996)
    # private scenes (#2996 rule 5) and the entries said in each (#4110)
    "memory_private_scenes": ("memory_private_scenes", "memory_private_scene_entries"),
    "memory_scenes": ("memory_scenes",),  # the scene of a waiting question (#3596)
    "memory_kind_offers": ("memory_kind_offers",),  # the DM's Not now / Never on kinds (#3033)
    "memory_story_chain": ("memory_story_chain",),  # where the story is (#4173 slice 4)
    "house_rules": ("house_rules",),
    "house_rule_wins": ("house_rule_wins",),
    "homebrew": ("homebrew_entries",),
    "adventure": ("adventure_documents",),
    "plan_spend": ("plan_spend",),
    "site_approvals": ("site_approvals",),
    "map_notes": ("map_notes",),
    "recap_style_notes": ("recap_style_notes",),
    "recap_must_haves": ("recap_must_haves",),  # the list every recap is written to (#3328)
    "recap_style_examples": ("recap_style_examples",),
    "import_speakers": ("import_speakers",),
    "campaign_speakers": ("campaign_speakers",),  # speakers without Discord, negative ids (#3305)
    "import_consents": ("import_consents",),  # what the uploader confirmed, per speaker (#3305)
    "speaker_erasures": ("speaker_erasures",),  # whose lines a DM removed here (#3305)
    "rule_set_follows": ("rule_set_follows",),
    "rule_sets": ("rule_sets", "rule_set_versions", "rule_set_editors"),
    "game_clock": ("game_clocks", "game_clock_groups", "game_clock_log"),
    "game_effects": ("game_effects",),
    # (only ready jobs are carried today, which is part of what #2552 lists)
    "recaps": ("recap_jobs",),
    "recap_rights": ("recap_upload_rights",),
    "recap_accepted": ("recap_accepted",),  # each approved version of a recap (#2122)
    "session_notes": ("session_notes",),  # each session's beat sheet, kept for good (#3026)
    "plot_issues": ("plot_issues",),  # PlotBot's issues and the DM's answers (#2122)
    "plot_fine": ("plot_fine",),  # what the DM said was not a problem (#2122)
    "memory_heard": ("memory_heard",),
    # The DM's answers to the after-session report's items, which cannot be made again (#2661)
    "report_answers": ("report_answers",),
    # carries no table of its own: the build stamps of the others' rows (#3751)
    "lineage": (),
}

# The extra files of a backup (#2552): the tables each one carries. Not registered sections: they
# are written and read by `campaigns/parts.py` beside the main file, whole sessions at a time.
PART_TABLES: dict[str, tuple[str, ...]] = {
    "transcripts": (
        "transcript_sessions",
        "transcript_lines",
        "transcript_suggestions",
        "transcript_respells",
        "session_imports",
    ),
}

# Table -> why a backup does not carry it, and the decision that says so. A backup is downloadable
# by anyone in the server, hence the private ones; the rest are runtime state, logs, waits and
# pointers, or are made again by reading.
_RUNTIME = "runtime state or a log, not content (Supervisor, #2553)"
_WAIT = "a wait or a pointer, kept out by its schema comment"
_PLAN_READ = "made again by reading the adventure again (PLAN:170-172, #1714)"
_PLAN_LIKE = "like the plan: it points into what is read again (its schema comment)"
_QUEUE = "a request still waiting for an answer: a restored campaign starts with none"
_MEMBER_IDS = "Discord ids of this server's members: not in a file anyone in the server may get"
_KEY = "a key to a publisher's set, which must not travel in a file anyone in the server may get"
_VOICE_CO = (
    "an object on the voice company's one shared account, not in our data: a file could point a "
    "campaign at another's, two campaigns could share it, and a name change deletes it "
    "(Supervisor, #2604). A restored campaign makes its own when it makes audio"
)
NOT_IN_BACKUP: dict[str, str] = {
    "import_state": "what an import's scans leave for its one end-of-import report (#4904): "
    "counts, ids, the names they added and the name-pass reports (spellings as heard, short bits "
    "of lines), taken when the report is made. A restored campaign has no import under way",
    "outbox": "what a worker wants the bot to say in Discord (#3843): ids and counts, delivered "
    "within seconds and swept after a few days. A restored campaign has nothing waiting to say",
    "sheet_waits": "a D&D Beyond sheet link the DM gave in the wizard for a character with no "
    "player yet, waiting for the player (#4205): the address and a time, no sheet and no person. "
    "A request still waiting, like the wizard's own draft; the link is read when the character "
    "has a player, and is added again on the Sheets page if a restore loses it",
    "ai_credit_spend": "what each AI call made for the DM's uploads and imports cost, in credits "
    "(#4005): counts and times only, a ledger like plan_spend. A restored campaign starts its "
    "month fresh, and the account's total (owner_credits) is the person's, never the campaign's",
    "memory_hand_over_both": 'the DM\'s "Yes, both have it" answers about a one-of-a-kind '
    "item (#4115): ids and a time, so DMbot doesn't ask about the same two holders again. An "
    "answer to a question, like name_not_same: a restored campaign may ask it once more",
    "import_more_names": "names an imported session's name scan heard past its first 10, waiting "
    "for the DM's 📝 More names (#5055 B): each row hangs off its session, which a restore makes "
    "again under a new id. A restored campaign starts with none, as with any request still waiting",
    "memory_met": "beings the party met in play and nobody named yet, waiting for the DM to name "
    "one (#3172 slice 5): each row hangs off its session, which a restore makes again under a new "
    "id, and holds the DM's words and line numbers from it. A restored campaign starts with none, "
    "as with any request still waiting; one the DM named is an entry, which a backup carries",
    "question_counts": "the count of each kind of question waiting for the DM, made again every "
    "minute by the bot: counts and times only (#3435)",
    "question_notices": "the timer of the 'Questions for you' reminders for each DM: step, next "
    "time and message ids only, made again by the next round (#3435)",
    "dm_waiting_sent": "which 'things wait for you' private message was already sent after a "
    "lore upload or an import: keys and times only, so a restart does not send it twice (#3314)",
    "theatre_runs": "whether a script of a session is being made, with counts and times only: "
    "pressing the button again makes it (#3244)",
    "theatre_lines": "the theatrical transcript of a session (DM-only): made from the cleaned "
    "lines by an AI and made again on request, never carries content of its own (#3244)",
    "import_clock_offers": "the game minute an imported session ended at and what became of the "
    "offer to set the clock there: a minute and a state code, made again by the next import; a "
    "pending offer means nothing after a restore (#3199)",
    "memory_link_sources": "the upload label a kept connection came from, for the line panel: "
    "provenance of working data: the upload's label and, for the DM's Why, the reader's quote "
    "of up to 240 characters (kept only for an upload the DM confirmed the right to use, shown to "
    "the DM alone; a quote from an upload known to be the DM's own writing may also go to the "
    "owner's private repository, in a graph improvement report, #3742); a restored campaign's "
    "connections read as added by hand (#2946, #3606)",
    "after_session_jobs": "a live session's slow after-session reads handed to the worker: ids, "
    "times, a lease and a state, never a word of the session; a working queue made again for "
    "each session (#4905)",
    "memory_card_summaries": "a character's one sentence and where and when they were first met "
    "and last mentioned (#5050): made by a background job from the entry's player-safe facts and "
    "the transcripts, DMbot's own words and ids only, never a quote; a restored campaign's cards "
    "read 'still writing' until the job has run again",
    "memory_name_sessions": "which session a waiting name was made in, by the session's start "
    "(#4043): a time and an id only, for the split-party check, kept only while a name waits; a "
    "restored campaign's waiting names fall back to the check's older guess by time, which may "
    "pick the wrong session (the DM can still choose who knows a name)",
    "memory_name_sources": "which upload a name was read from, for the Names page's filter: "
    "provenance of working data (an upload id or label, a time, and the heading of the section "
    "the name was read under: at most 60 characters of the DM's document, shown to the DM alone, "
    "#5050), made again by the next read; a restored campaign's names read as not known yet "
    "(#3675)",
    "memory_trait_offers": "a lore upload's lineage or class for a character the campaign already "
    "has, waiting for the DM's Keep it or Not this (#3926): the trait, the reader's quote of the "
    "DM's own text (up to 240 characters, DM-only) and the upload's label; a question is made "
    "again by the next read, and a kept one is the character's rules link, which a backup carries; "
    "a language heard in a session (#4745) also holds who said it (ids) and the session's id, and "
    "goes with their forget or the session's",
    "memory_npc_guesses": "DMbot's guesses of which NPCs and groups know a lore name, waiting for "
    "the DM to confirm it (#2959): entry ids and a certainty, never words; made again by the next "
    "read, and the ones already confirmed are knowers, which a backup carries",
    "memory_who_answers": "the AI's ranked answers for a name waiting on 'Who is this?' (DM-only): "
    "entry ids, kinds and confidence words DMbot chose, never a transcript line; made again each "
    "session and swept once the name is answered (#3602)",
    "graph_review_pending": "the DM's graph clean-up fixes waiting 15 minutes for DMbot's "
    "careful check (DM-only, ids only): bookkeeping that is gone within the hour (#3741)",
    "graph_reviews": "DMbot's reports of what it missed, behind the campaign's \"share to improve "
    "DMbot\" switch (DM-only): about DMbot, not the campaign's story, deleted by Stop recording me "
    "and when the switch goes off (#3741)",
    "ai_feed": "the first 500 characters of each AI prompt and reply of a lore read or an import, "
    "for the DM's live windows (DM-only): kept 24 hours at most, deleted by Stop recording me, "
    "and a short-lived view of a job that is gone when a backup is restored (#3710)",
    "rel_ties": "the relationship reader's ties for a session (DM-only, read only by the "
    "comparison against the old reader): made by an AI from the script and made again on request, "
    "never carries content of its own (#3244)",
    "web_backups": "a request for a copy for the website and the copy made for it, kept 15 "
    "minutes: a copy of a copy, never content (#2554)",
    "web_backup_parts": "the transcripts files of a website copy, kept with it for 15 minutes: a "
    "copy of a copy, never content (#2772)",
    "recap_dictionaries": _VOICE_CO,
    "active_sessions": _RUNTIME,
    "campaign_handover_offers": _RUNTIME,
    "image_day_use": _RUNTIME,
    "hear_use": _RUNTIME,
    "campaign_channel_people": _MEMBER_IDS,  # members a DM let see the channels by hand (#3891)
    "lore_pdf_staged": "a lore PDF sent from the website while it waits to be counted and "
    "read (ids and numbers only, no file name or word; one for each campaign): a file in transit, "
    "gone within a day, never in a backup (#4762)",
    "web_join_choices": 'what DMbot worked out for a DM\'s "Let me choose" page (ids, counts and '
    "story thread names), gone within an hour and worked out again from the graph (#4799)",
    "web_reveals": 'what DMbot worked out for a DM\'s "Things the characters learned" page (names '
    "and the statements in words), gone within an hour and worked out again from the graph "
    "(#3863)",
    "continuity_hits": "the continuity heads-ups DMbot worked out for the website on the DM's "
    "ask (pointers only, no words), gone within a day and worked out again on the next ask "
    "(#3695)",
    "name_found": "how the after-session step found a waiting name and a pointer to the line "
    "that made it a name (no words), gone once the name is answered; a restored campaign's cards "
    "show no quote (#5133)",
    "web_rule_takes": "a day-long undo handle for a website pick of a followed set's changes; "
    "a restored campaign has nothing to undo (#4841)",
    "upload_notices": _RUNTIME,  # each lore upload's notice and the changes it made (#3878)
    "web_peeks": _RUNTIME,
    "plot_checks": "PlotBot's run state for a recap (running, failed, when): rebuilt by the next "
    "check, nothing the DM wrote (0210, PLAN)",
    "plot_chat": "the DM's talk with PlotBot about one issue, with its Save / Not that proposals: "
    "a working conversation, nothing in the story until the DM presses Save (PLAN, #2123 slice 1)",
    "npc_notes": "each person's own private 'My notes' never go into a backup (PLAN:1427)",
    "npc_roster": "derived, made again from the names (its schema comment)",
    "house_rules_file": "the private share link of the DM's rules file (PLAN:677)",
    "npcs_channel_messages": "message ids of one server's channel (PLAN:1401)",
    "name_not_same": "the DM's alone (PLAN:1987)",
    "plan_nodes": _PLAN_READ,
    "plan_links": _PLAN_READ,
    "adventure_reads": _PLAN_READ,
    "adventure_chunks": "the adventure's text is never in a backup, only its list "
    "(PLAN:167-170, #1698)",
    "plan_position": _PLAN_LIKE,
    "plan_divergences": _PLAN_LIKE,
    "plan_same_as": _PLAN_LIKE,
    "import_plays": _WAIT,
    "said_as_suggestions": _WAIT,
    "name_later": _WAIT,
    "name_answers": _WAIT,
    "recap_holds": _WAIT,
    "recap_requests": _WAIT,
    "recap_name_checks": _WAIT,
    "backstory_links": _WAIT,
    "backstory_which": _WAIT,
    # (story threads waiting for the DM, #4453, #4522: a lore re-read rebuilds the lore ones, and a
    # session's point at its lines by when they began, which a restore into another server may not
    # match, and quote people whose consent a backup doesn't carry; the kept threads are in it)
    "thread_suggestions": _WAIT,
    "time_limit_told": _WAIT,  # (#4448: which messages were said; a restore tells afresh)
    "secret_exposures": _WAIT,
    # (the 🤫 questions waiting for the DM, #4524: point at items by id, and quote people whose
    # consent a backup doesn't carry; what the DM answered is in the items themselves)
    "secret_questions": _WAIT,
    # (#4537: "What does Mira know about what came before?"; what the DM answered is in the
    # who-knows rows themselves, and a restored campaign's DM tells a character more from any card)
    "memory_join_questions": _WAIT,
    "thread_progress": _WAIT,  # (a re-read rebuilds it: #4522 5b, ruling A)
    "name_actions": _WAIT,
    "setting_actions": _WAIT,
    "said_as_listens": _WAIT,  # a DM's clip while it becomes letters, gone in an hour (#2316)
    "said_as_hears": _WAIT,  # a press of Hear it: typed words and a clip, gone in an hour
    "upload_undos": _WAIT,  # a press of Undo this upload: ids and counts, gone in a day (#3879)
    "trait_answers": _WAIT,  # a Yes or No on a lineage or class question, gone in a day (#3946)
    "hand_over_answers": _WAIT,  # a "Does Claude still have it?" answer, gone in a day (#4122)
    "hand_over_questions": 'the bot\'s list of "Does Claude still have it?" questions for the '
    "website (#4122): ids and a time, written again every minute from the campaign's connections",
    "script_makes": _WAIT,  # a press of Make the script: ids and counts, gone in a day (#3899)
    "picture_actions": _WAIT,
    "speaker_removals": _QUEUE,
    "web_rule_actions": _WAIT,
    "web_house_rule_actions": _WAIT,
    "web_recap_style_actions": _WAIT,
    "web_report_requests": _WAIT,
    "lore_uploads": _WAIT,
    "web_house_file_actions": _WAIT,
    "web_sheet_actions": _WAIT,
    "web_line_fixes": _WAIT,
    "web_connection_reads": _WAIT,
    "web_adventure_gives": _WAIT,
    "web_adventure_matches": _WAIT,
    "web_adventure_guides": _WAIT,
    "web_adventure_reads": _WAIT,
    "web_adventure_removals": _WAIT,
    "web_calendar_saves": _WAIT,
    "rule_set_codes": "a share code is a bearer secret; a restored publisher gets a new one "
    "(Supervisor, #2553; PLAN:947)",
    "memory_mentions": "where each name was said, made again as lines are read (PLAN:164)",
    "memory_changes": "the change log: a restore starts a fresh undo history (PLAN:164)",
    "owner_campaigns": "the owner's own list, rebuilt from who owns the restored campaign "
    "(PLAN:3722)",
    "merge_restores": "the undo record of one name merge (PLAN:1971)",
    "memory_vectors": "meaning-search numbers made from campaign text (and a line's own words, "
    "and added story roles' texts): "
    "made again from the text, and never carried, so a person's words leave no copy (#2664)",
    "name_pass_reports": "the name pass's report and Undo record: a run's history, the fixes "
    "themselves are in the transcript (#2684)",
    "name_pass_fixes": "the name pass's report and Undo record: a run's history, the fixes "
    "themselves are in the transcript (#2684)",
    "memory_differences": "what the party has wrong, with PlotBot's sort: made again by the next "
    "check (#2661); the DM's answers to them are the `report_answers` section",
    "game_clock_group_log": "who was in which split-party group, by character id: the ids in a "
    "file are the file's, a restored campaign starts a new history, and a split's membership is "
    "a moment of play, not story; lines from before the restore read as not known (#3131)",
    "memory_report_runs": _RUNTIME,
    "memory_contradictions": "PlotBot's contradiction candidates and grades: made again by the "
    "next pass, nothing the DM wrote (#2660)",
    # Decided on #2552 (Supervisor, 2026-10-23):
    "session_usage": "the hours meter: a restore must not reset or double it",
    "waiting_name_questions": _QUEUE,
    "pack_suggestions": _QUEUE,
    "pack_suggestions_sent": _QUEUE,
    "fightbot_players": "live state: who is in a fight right now",
    "rule_set_suggestions": _KEY,
    "rule_set_suggestions_sent": _KEY,
}

# Tables a backup should carry and does not yet: empty since #2552 (the test keeps the list so a
# table can be parked here again while its section is built). `transcript_lines` has no
# `campaign_id`; it hangs off `transcript_sessions` (the test follows foreign keys to find such
# tables).
OWED_TO_BACKUP: tuple[str, ...] = (
    # kept pictures: the rows and the files go into a backup in the bot step of #3274
    "campaign_pictures",
    # a map is a kept picture with its two yeses (#4344): it goes into a backup with its picture
    "campaign_maps",
    # a map's pins, paths and areas (#4670): they go into a backup with their map
    "map_features",
)


def backed_up() -> frozenset[str]:
    """The tables some registered backup section carries."""
    return frozenset(
        t for tables in (*SECTION_TABLES.values(), *PART_TABLES.values()) for t in tables
    )


# Columns of a campaign's tables that hold an id from one Discord server (a channel or a message),
# with what a move does to them. Looked up through the new server's own guild they find nothing, so
# the ones left alone are harmless until the DM screen is made again with /dmbot start; the others
# are cleared so nothing tries to edit a message that is not there.
SERVER_BOUND_COLUMNS: dict[str, str] = {
    "campaigns.*_channel_id": "cleared by the move (and the pinned message id with them)",
    "campaign_pictures.message_id": "set to 0 by the move, which is what a restored picture has",
    "game_clocks.channel_id": "cleared by the move",
    "game_clocks.message_id": "cleared by the move",
    "game_clocks.players_channel_id": "cleared by the move",
    "game_clocks.players_message_id": "cleared by the move",
    "map_notes.message_id": "set to 0 by the move, which is what a restored note has",
    "npcs_channel_messages.message_id": "rows removed by the move; the list is posted again",
    "recap_holds.channel_id": "left: the new server finds no such channel until /dmbot start",
    "active_sessions.screen_channel_id": "none: a campaign with a running session does not move",
    "active_sessions.voice_channel_id": "none: a campaign with a running session does not move",
    "question_notices.message_id": "a message in the DM's private chat, which belongs to no "
    "server, so it stays valid after a move (#3435)",
    "campaign_handover_offers.message_id": "none: the offer is removed by the move",
    "upload_notices.channel_id": "left: the notice stays in the old server; its buttons name the "
    "old server, so they find nothing after a move",
    "upload_notices.message_id": "left: as its channel",
    "memory_thread_parts.thread_id": "not Discord's: a story thread entry of the campaign's memory "
    "(#4471), which moves with the campaign like every entry",
    "memory_thread_guesses.thread_id": "not Discord's: a story thread entry of the campaign's "
    "memory (#4655 7b), which moves with the campaign like every entry",
    "thread_progress.thread_id": "not Discord's: a story thread entry of the campaign's memory "
    "(#4522 5b), which moves with the campaign like every entry",
}
