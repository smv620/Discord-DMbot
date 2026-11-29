import unittest
from pathlib import Path

from dmbot.config import ConfigError, load_settings

BASE = {"DISCORD_TOKEN": "t", "EARS_SHARED_SECRET": "s", "DATABASE_URL": "postgresql://x"}


class ConfigTests(unittest.TestCase):
    def test_defaults(self) -> None:
        s = load_settings(BASE)
        self.assertEqual((s.ears_host, s.ears_port, s.dev_guild_id), ("127.0.0.1", 8765, None))
        self.assertEqual(s.data_dir, Path("data"))

    def test_names_missing(self) -> None:
        with self.assertRaisesRegex(ConfigError, "DISCORD_TOKEN, EARS_SHARED_SECRET, DATABASE_URL"):
            load_settings({})

    def test_bad_values(self) -> None:
        with self.assertRaises(ConfigError):
            load_settings({**BASE, "EARS_WS_PORT": "x"})
        with self.assertRaises(ConfigError):
            load_settings({**BASE, "DISCORD_DEV_GUILD_ID": "abc"})
        with self.assertRaises(ConfigError):
            load_settings({**BASE, "DISCORD_CLEAR_GUILD_COMMANDS": "1,abc"})

    def test_the_servers_to_clear_are_listed_with_commas(self) -> None:
        self.assertEqual(load_settings(BASE).clear_guild_commands, ())
        got = load_settings({**BASE, "DISCORD_CLEAR_GUILD_COMMANDS": "11, 22,"})
        self.assertEqual(got.clear_guild_commands, (11, 22))


class PoolSize(unittest.TestCase):
    def test_ten_unless_set_so_nothing_changes_for_a_deployment_that_sets_nothing(self) -> None:
        self.assertEqual(load_settings(BASE).database_pool_max, 10)
        self.assertEqual(load_settings({**BASE, "DATABASE_POOL_MAX": ""}).database_pool_max, 10)

    def test_a_pod_can_take_a_smaller_or_larger_pool(self) -> None:
        for raw, want in (("4", 4), ("1", 1), ("100", 100)):
            self.assertEqual(
                load_settings({**BASE, "DATABASE_POOL_MAX": raw}).database_pool_max, want
            )

    def test_nonsense_is_refused_with_a_plain_message(self) -> None:
        for raw in ("0", "101", "-2", "ten", "4.5", "1000", "\u00b2"):
            with self.assertRaisesRegex(ConfigError, "DATABASE_POOL_MAX must be a number"):
                load_settings({**BASE, "DATABASE_POOL_MAX": raw})


class SidebarRecall(unittest.TestCase):
    def test_the_sidebar_uses_the_confirmed_story_unless_switched_off(self) -> None:
        s = load_settings(BASE)
        self.assertEqual((s.sidebar_recall, s.sidebar_recall_budget), (True, 1000))
        off = load_settings(
            {**BASE, "DMBOT_SIDEBAR_RECALL": "0", "DMBOT_SIDEBAR_RECALL_BUDGET": "400"}
        )
        self.assertEqual((off.sidebar_recall, off.sidebar_recall_budget), (False, 400))
        for name, bad in (
            ("DMBOT_SIDEBAR_RECALL", "maybe"),
            ("DMBOT_SIDEBAR_RECALL_BUDGET", "199"),
            ("DMBOT_SIDEBAR_RECALL_BUDGET", "4001"),
            ("DMBOT_SIDEBAR_RECALL_BUDGET", "lots"),
        ):
            with self.assertRaisesRegex(ConfigError, name):
                load_settings({**BASE, name: bad})


class ShardAndLogSettings(unittest.TestCase):
    def test_defaults(self) -> None:
        from dmbot.sharding import ShardSettings

        s = load_settings(BASE)
        self.assertEqual(s.shards, ShardSettings(1, (0,)))
        self.assertEqual((s.log_format, s.log_level), ("text", "INFO"))

    def test_read(self) -> None:
        s = load_settings(
            {
                **BASE,
                "SHARD_COUNT": "4",
                "SHARD_IDS": "2,3",
                "LOG_FORMAT": "JSON",
                "LOG_LEVEL": "debug",
            }
        )
        self.assertEqual((s.shards.count, s.shards.ids), (4, (2, 3)))
        self.assertEqual((s.log_format, s.log_level), ("json", "DEBUG"))

    def test_bad_values(self) -> None:
        for env, message in (
            ({"SHARD_COUNT": "x"}, "SHARD_COUNT"),
            ({"SHARD_COUNT": "2", "SHARD_IDS": "5"}, "SHARD_IDS"),
            ({"LOG_FORMAT": "xml"}, "LOG_FORMAT"),
            ({"LOG_LEVEL": "loud"}, "LOG_LEVEL"),
        ):
            with self.subTest(env=env), self.assertRaisesRegex(ConfigError, message):
                load_settings({**BASE, **env})


class MemorySettings(unittest.TestCase):
    def test_undo_is_kept_30_days_by_default(self) -> None:
        self.assertEqual(load_settings(BASE).memory_keep_days, 30)

    def test_read(self) -> None:
        s = load_settings({**BASE, "MEMORY_CHANGELOG_KEEP_DAYS": " 7 "})
        self.assertEqual(s.memory_keep_days, 7)

    def test_bad_values(self) -> None:
        for raw in ("0", "-1", "x", "1.5", "²", "3651", "9" * 30):
            with (
                self.subTest(raw=raw),
                self.assertRaisesRegex(ConfigError, "MEMORY_CHANGELOG_KEEP_DAYS"),
            ):
                load_settings({**BASE, "MEMORY_CHANGELOG_KEEP_DAYS": raw})


class PlanChecksSetting(unittest.TestCase):
    def test_off_by_default_with_no_site_address(self) -> None:
        s = load_settings(BASE)
        self.assertFalse(s.enforce_plans)
        self.assertEqual(s.site_url, "")

    def test_on_and_off_words(self) -> None:
        for raw, expected in (
            ("1", True),
            ("true", True),
            ("ON", True),
            ("0", False),
            ("off", False),
        ):
            self.assertEqual(
                load_settings({**BASE, "DMBOT_ENFORCE_PLANS": raw}).enforce_plans, expected
            )

    def test_a_typo_is_refused_not_guessed(self) -> None:
        with self.assertRaisesRegex(ConfigError, "DMBOT_ENFORCE_PLANS must be 1"):
            load_settings({**BASE, "DMBOT_ENFORCE_PLANS": "yes please"})

    def test_the_sidebar_is_off_unless_switched_on(self) -> None:
        self.assertFalse(load_settings(BASE).sidebar_on)
        self.assertTrue(load_settings({**BASE, "DMBOT_SIDEBAR": "1"}).sidebar_on)
        self.assertFalse(load_settings({**BASE, "DMBOT_SIDEBAR": "off"}).sidebar_on)
        self.assertFalse(load_settings(BASE).story_extractor_on)  # off unless asked for
        self.assertTrue(load_settings({**BASE, "DMBOT_STORY_EXTRACTOR": "1"}).story_extractor_on)
        self.assertFalse(load_settings(BASE).story_readings_on)  # off unless asked
        self.assertTrue(load_settings({**BASE, "DMBOT_STORY_READINGS": "1"}).story_readings_on)
        self.assertFalse(load_settings(BASE).story_scenes_on)  # off unless asked (#3596)
        self.assertTrue(load_settings({**BASE, "DMBOT_STORY_SCENES": "1"}).story_scenes_on)
        with self.assertRaisesRegex(ConfigError, "DMBOT_STORY_SCENES must be 1"):
            load_settings({**BASE, "DMBOT_STORY_SCENES": "maybe"})
        self.assertFalse(load_settings(BASE).story_deeds_on)  # off unless asked (#3175)
        self.assertTrue(load_settings({**BASE, "DMBOT_STORY_DEEDS": "1"}).story_deeds_on)
        self.assertFalse(load_settings(BASE).story_who_on)  # off unless asked (#3602)
        self.assertTrue(load_settings({**BASE, "DMBOT_STORY_WHO": "on"}).story_who_on)
        # applying (slice 4): off unless asked, and never without the ranking it needs
        self.assertFalse(load_settings({**BASE, "DMBOT_STORY_WHO": "on"}).story_who_apply_on)
        self.assertFalse(load_settings({**BASE, "DMBOT_STORY_WHO_APPLY": "on"}).story_who_apply_on)
        both = {**BASE, "DMBOT_STORY_WHO": "on", "DMBOT_STORY_WHO_APPLY": "on"}
        self.assertTrue(load_settings(both).story_who_apply_on)
        with self.assertRaises(ConfigError):
            load_settings({**BASE, "DMBOT_STORY_WHO_APPLY": "maybe"})
        with self.assertRaises(ConfigError):
            load_settings({**BASE, "DMBOT_STORY_WHO": "maybe"})
        with self.assertRaisesRegex(ConfigError, "DMBOT_STORY_DEEDS must be 1"):
            load_settings({**BASE, "DMBOT_STORY_DEEDS": "maybe"})
        self.assertFalse(load_settings(BASE).recap_by_rank_on)  # off unless asked (#3172)
        self.assertTrue(load_settings({**BASE, "DMBOT_RECAP_BY_RANK": "1"}).recap_by_rank_on)
        with self.assertRaisesRegex(ConfigError, "DMBOT_RECAP_BY_RANK must be 1"):
            load_settings({**BASE, "DMBOT_RECAP_BY_RANK": "maybe"})
        self.assertFalse(load_settings(BASE).remembered_players_on)  # off unless asked (#4724)
        self.assertTrue(
            load_settings({**BASE, "DMBOT_REMEMBERED_PLAYERS": "1"}).remembered_players_on
        )
        with self.assertRaisesRegex(ConfigError, "DMBOT_REMEMBERED_PLAYERS must be 1"):
            load_settings({**BASE, "DMBOT_REMEMBERED_PLAYERS": "maybe"})
        self.assertFalse(load_settings(BASE).recap_colour_on)  # off unless asked (#4721)
        self.assertTrue(load_settings({**BASE, "DMBOT_RECAP_COLOUR": "1"}).recap_colour_on)
        with self.assertRaisesRegex(ConfigError, "DMBOT_RECAP_COLOUR must be 1"):
            load_settings({**BASE, "DMBOT_RECAP_COLOUR": "maybe"})
        self.assertFalse(load_settings(BASE).recap_reveals_on)  # off unless asked (#4737)
        self.assertTrue(load_settings({**BASE, "DMBOT_RECAP_REVEALS": "1"}).recap_reveals_on)
        with self.assertRaisesRegex(ConfigError, "DMBOT_RECAP_REVEALS must be 1"):
            load_settings({**BASE, "DMBOT_RECAP_REVEALS": "maybe"})
        self.assertFalse(load_settings(BASE).story_family_only)
        self.assertTrue(load_settings({**BASE, "DMBOT_STORY_FAMILY_ONLY": "1"}).story_family_only)
        with self.assertRaisesRegex(ConfigError, "DMBOT_STORY_FAMILY_ONLY must be 1"):
            load_settings({**BASE, "DMBOT_STORY_FAMILY_ONLY": "maybe"})
        with self.assertRaisesRegex(ConfigError, "DMBOT_STORY_READINGS must be 1"):
            load_settings({**BASE, "DMBOT_STORY_READINGS": "maybe"})

    def test_web_calendar_switch_is_off_by_default(self) -> None:
        self.assertFalse(load_settings(BASE).web_calendar_on)
        self.assertTrue(load_settings({**BASE, "DMBOT_WEB_CALENDAR": "on"}).web_calendar_on)
        with self.assertRaisesRegex(ConfigError, "DMBOT_WEB_CALENDAR must be 1"):
            load_settings({**BASE, "DMBOT_WEB_CALENDAR": "maybe"})

    def test_wizard_link_switch_is_off_by_default(self) -> None:
        self.assertFalse(load_settings(BASE).wizard_link_on)
        self.assertTrue(load_settings({**BASE, "DMBOT_WIZARD_LINK": "on"}).wizard_link_on)
        with self.assertRaisesRegex(ConfigError, "DMBOT_WIZARD_LINK must be 1"):
            load_settings({**BASE, "DMBOT_WIZARD_LINK": "maybe"})

    def test_worker_switch_is_off_by_default_and_refuses_a_bad_word(self) -> None:
        self.assertFalse(load_settings(BASE).worker_on)
        self.assertTrue(load_settings({**BASE, "DMBOT_WORKER": "1"}).worker_on)
        with self.assertRaises(ConfigError):
            load_settings({**BASE, "DMBOT_WORKER": "maybe"})

    def test_theatre_switch_is_off_by_default(self) -> None:
        self.assertFalse(load_settings(BASE).theatre_on)
        self.assertTrue(load_settings({**BASE, "DMBOT_THEATRE_ON": "on"}).theatre_on)
        with self.assertRaisesRegex(ConfigError, "DMBOT_THEATRE_ON must be 1"):
            load_settings({**BASE, "DMBOT_THEATRE_ON": "maybe"})

    def test_the_recap_reads_the_script_only_with_the_script_switch(self) -> None:
        self.assertFalse(load_settings(BASE).recap_reads_script)
        both = {**BASE, "DMBOT_THEATRE_ON": "1", "DMBOT_RECAP_READS_SCRIPT": "on"}
        self.assertTrue(load_settings(both).recap_reads_script)
        alone = {**BASE, "DMBOT_RECAP_READS_SCRIPT": "1"}  # (needs the theatre switch)
        self.assertFalse(load_settings(alone).recap_reads_script)
        with self.assertRaisesRegex(ConfigError, "DMBOT_RECAP_READS_SCRIPT must be 1"):
            load_settings({**BASE, "DMBOT_RECAP_READS_SCRIPT": "maybe"})

    def test_relationship_reader_switch_is_off_by_default(self) -> None:
        self.assertFalse(load_settings(BASE).rel_read_on)
        self.assertTrue(load_settings({**BASE, "DMBOT_REL_READ_ON": "1"}).rel_read_on)
        with self.assertRaisesRegex(ConfigError, "DMBOT_REL_READ_ON must be 1"):
            load_settings({**BASE, "DMBOT_REL_READ_ON": "maybe"})

    def test_role_match_is_its_own_switch_inside_meaning_search(self) -> None:
        self.assertFalse(load_settings(BASE).role_match)
        on = load_settings({**BASE, "DMBOT_ROLE_MATCH": "1"})
        self.assertTrue(on.role_match)
        self.assertFalse(on.role_match_on)  # (no meaning search, no key: nothing is sent)
        both = {**BASE, "DMBOT_ROLE_MATCH": "1", "DMBOT_MEANING_SEARCH": "1", "VOYAGE_API_KEY": "k"}
        self.assertTrue(load_settings(both).role_match_on)
        with self.assertRaisesRegex(ConfigError, "DMBOT_ROLE_MATCH must be 1"):
            load_settings({**BASE, "DMBOT_ROLE_MATCH": "maybe"})

    def test_private_scenes_are_off_by_default(self) -> None:  # (#2996 rule 5)
        self.assertFalse(load_settings(BASE).private_scenes_on)
        self.assertTrue(load_settings({**BASE, "DMBOT_PRIVATE_SCENES": "1"}).private_scenes_on)
        with self.assertRaisesRegex(ConfigError, "DMBOT_PRIVATE_SCENES must be 1"):
            load_settings({**BASE, "DMBOT_PRIVATE_SCENES": "maybe"})

    def test_the_scene_filter_is_off_by_default(self) -> None:  # (#4173 slice 4)
        self.assertFalse(load_settings(BASE).scene_filter_on)
        self.assertTrue(load_settings({**BASE, "DMBOT_SCENE_FILTER": "1"}).scene_filter_on)
        with self.assertRaisesRegex(ConfigError, "DMBOT_SCENE_FILTER must be 1"):
            load_settings({**BASE, "DMBOT_SCENE_FILTER": "maybe"})

    def test_picture_names_are_off_by_default(self) -> None:  # (#4003)
        self.assertFalse(load_settings(BASE).picture_names_on)
        self.assertTrue(load_settings({**BASE, "DMBOT_PICTURE_NAMES": "1"}).picture_names_on)
        with self.assertRaisesRegex(ConfigError, "DMBOT_PICTURE_NAMES must be 1"):
            load_settings({**BASE, "DMBOT_PICTURE_NAMES": "maybe"})

    def test_who_learned_what_is_off_by_default(self) -> None:
        self.assertFalse(load_settings(BASE).story_reveals_on)
        self.assertTrue(load_settings({**BASE, "DMBOT_STORY_REVEALS": "1"}).story_reveals_on)
        with self.assertRaisesRegex(ConfigError, "DMBOT_STORY_REVEALS must be 1"):
            load_settings({**BASE, "DMBOT_STORY_REVEALS": "maybe"})
        self.assertFalse(load_settings(BASE).story_reveals_precheck)
        on = {**BASE, "DMBOT_STORY_REVEALS_PRECHECK": "1"}
        self.assertTrue(load_settings(on).story_reveals_precheck)
        with self.assertRaisesRegex(ConfigError, "DMBOT_STORY_REVEALS_PRECHECK must be 1"):
            load_settings({**BASE, "DMBOT_STORY_REVEALS_PRECHECK": "maybe"})

    def test_session_story_threads_are_off_by_default(self) -> None:  # (#4522)
        self.assertFalse(load_settings(BASE).story_threads_on)
        self.assertTrue(load_settings({**BASE, "DMBOT_STORY_THREADS": "1"}).story_threads_on)
        with self.assertRaisesRegex(ConfigError, "DMBOT_STORY_THREADS must be 1"):
            load_settings({**BASE, "DMBOT_STORY_THREADS": "maybe"})

    def test_map_answers_are_off_by_default(self) -> None:  # (#4670 4b)
        self.assertFalse(load_settings(BASE).map_measure_on)
        self.assertTrue(load_settings({**BASE, "DMBOT_MAP_MEASURE": "1"}).map_measure_on)
        with self.assertRaisesRegex(ConfigError, "DMBOT_MAP_MEASURE must be 1"):
            load_settings({**BASE, "DMBOT_MAP_MEASURE": "maybe"})

    def test_map_layers_are_off_by_default(self) -> None:  # (#4259 8a)
        self.assertFalse(load_settings(BASE).map_layers_on)
        self.assertTrue(load_settings({**BASE, "DMBOT_MAP_LAYERS": "1"}).map_layers_on)
        with self.assertRaisesRegex(ConfigError, "DMBOT_MAP_LAYERS must be 1"):
            load_settings({**BASE, "DMBOT_MAP_LAYERS": "maybe"})

    def test_grading_contradictions_is_off_unless_asked(self) -> None:
        self.assertFalse(load_settings(BASE).story_contradictions_on)
        self.assertTrue(
            load_settings({**BASE, "DMBOT_STORY_CONTRADICTIONS": "1"}).story_contradictions_on
        )
        with self.assertRaisesRegex(ConfigError, "DMBOT_STORY_CONTRADICTIONS must be 1"):
            load_settings({**BASE, "DMBOT_STORY_CONTRADICTIONS": "maybe"})
        with self.assertRaisesRegex(ConfigError, "DMBOT_STORY_EXTRACTOR must be 1"):
            load_settings({**BASE, "DMBOT_STORY_EXTRACTOR": "maybe"})

    def test_the_questions_notices_are_off_unless_asked_for(self) -> None:
        self.assertFalse(load_settings(BASE).questions_on)
        self.assertTrue(load_settings({**BASE, "DMBOT_QUESTIONS": "1"}).questions_on)
        self.assertFalse(load_settings({**BASE, "DMBOT_QUESTIONS": "0"}).questions_on)

    def test_recaps_are_off_unless_switched_on(self) -> None:
        self.assertFalse(load_settings(BASE).recaps_on)
        self.assertTrue(load_settings({**BASE, "DMBOT_RECAPS": "1"}).recaps_on)
        with self.assertRaisesRegex(ConfigError, "DMBOT_RECAPS must be 1"):
            load_settings({**BASE, "DMBOT_RECAPS": "sometimes"})

    def test_recap_audio_needs_the_switch_a_key_and_a_voice_and_is_checked(self) -> None:
        on = {**BASE, "DMBOT_RECAPS": "1"}
        self.assertFalse(load_settings(on).recap_audio_on)  # no key: text-only
        self.assertFalse(
            load_settings({**on, "ELEVENLABS_API_KEY": "k"}).recap_audio_on
        )  # no voice
        both = {**on, "ELEVENLABS_API_KEY": "k", "ELEVENLABS_VOICE_ID": "abc123"}
        self.assertTrue(load_settings(both).recap_audio_on)
        self.assertFalse(load_settings({**both, "DMBOT_RECAPS": "0"}).recap_audio_on)
        self.assertNotIn("elevenlabs_key", repr(load_settings(both)))  # the key is never shown
        self.assertEqual(load_settings(BASE).recap_audio_max_credits, 20000)
        self.assertEqual(load_settings(BASE).elevenlabs_speech_model, "eleven_v3")
        self.assertEqual(
            load_settings({**BASE, "ELEVENLABS_SPEECH_MODEL": "eleven_v4"}).elevenlabs_speech_model,
            "eleven_v4",
        )
        with self.assertRaisesRegex(ConfigError, "ELEVENLABS_SPEECH_MODEL"):
            load_settings({**BASE, "ELEVENLABS_SPEECH_MODEL": "../x"})
        with self.assertRaisesRegex(ConfigError, "DMBOT_RECAP_AUDIO_MAX_CREDITS"):
            load_settings({**BASE, "DMBOT_RECAP_AUDIO_MAX_CREDITS": "5"})
        with self.assertRaisesRegex(ConfigError, "ELEVENLABS_VOICE_ID"):
            load_settings({**BASE, "ELEVENLABS_VOICE_ID": "../x"})

    def test_the_hear_it_allowance_has_a_default_and_is_checked(self) -> None:
        self.assertEqual(load_settings(BASE).hear_credits_per_month, 5000)
        got = load_settings({**BASE, "DMBOT_HEAR_CREDITS_PER_MONTH": "9000"})
        self.assertEqual(got.hear_credits_per_month, 9000)
        for bad in ("99", "200001", "lots", "-5", "1.5"):
            with self.subTest(bad=bad), self.assertRaisesRegex(ConfigError, "HEAR_CREDITS"):
                load_settings({**BASE, "DMBOT_HEAR_CREDITS_PER_MONTH": bad})

    def test_the_recall_budget_has_a_default_and_is_checked(self) -> None:
        self.assertEqual(load_settings(BASE).recall_budget, 4000)
        self.assertEqual(load_settings({**BASE, "DMBOT_RECALL_BUDGET": "9000"}).recall_budget, 9000)
        for bad in ("100", "50001", "lots", "-5"):
            with self.subTest(bad), self.assertRaisesRegex(ConfigError, "DMBOT_RECALL_BUDGET"):
                load_settings({**BASE, "DMBOT_RECALL_BUDGET": bad})

    def test_the_extractors_tier_and_call_limit(self) -> None:
        s = load_settings(BASE)
        self.assertEqual((s.story_extractor_tier, s.story_extractor_max_calls), ("fast", 480))
        self.assertEqual(s.story_extractor_max_calls_day, 960)
        s = load_settings(
            {
                **BASE,
                "DMBOT_STORY_EXTRACTOR_TIER": "Careful",
                "DMBOT_STORY_EXTRACTOR_MAX_CALLS": "9",
            }
        )
        self.assertEqual((s.story_extractor_tier, s.story_extractor_max_calls), ("careful", 9))
        for name, bad in (
            ("DMBOT_STORY_EXTRACTOR_TIER", "best"),
            ("DMBOT_STORY_EXTRACTOR_MAX_CALLS", "0"),
            ("DMBOT_STORY_EXTRACTOR_MAX_CALLS", "5001"),
            ("DMBOT_STORY_EXTRACTOR_MAX_CALLS", "many"),
            ("DMBOT_STORY_EXTRACTOR_MAX_CALLS", "²"),
            ("DMBOT_STORY_EXTRACTOR_MAX_CALLS_DAY", "0"),
            ("DMBOT_STORY_EXTRACTOR_MAX_CALLS_DAY", "50001"),
            ("DMBOT_STORY_EXTRACTOR_MAX_CALLS_DAY", "lots"),
        ):
            with self.assertRaisesRegex(ConfigError, name):
                load_settings({**BASE, name: bad})

    def test_continuity_levels_have_defaults_and_are_checked(self) -> None:
        levels = load_settings(BASE).continuity
        self.assertEqual((levels.possible, levels.probable, levels.likely), (0.25, 0.5, 0.8))
        self.assertEqual((levels.min_facts, levels.min_sessions), (50, 3))
        changed = load_settings({**BASE, "DMBOT_CONTINUITY_MIN_FACTS": "20"}).continuity
        self.assertEqual(changed.min_facts, 20)
        for name, bad in (
            ("DMBOT_CONTINUITY_LIKELY", "1.5"),
            ("DMBOT_CONTINUITY_POSSIBLE", "none"),
            ("DMBOT_CONTINUITY_MIN_SESSIONS", "0"),
        ):
            with self.subTest(name), self.assertRaisesRegex(ConfigError, name):
                load_settings({**BASE, name: bad})
        with self.assertRaisesRegex(ConfigError, "in that order"):
            load_settings({**BASE, "DMBOT_CONTINUITY_POSSIBLE": "0.9"})
        with self.assertRaisesRegex(ConfigError, "DMBOT_SIDEBAR must be 1"):
            load_settings({**BASE, "DMBOT_SIDEBAR": "maybe"})

    def test_the_site_address_loses_its_trailing_slash(self) -> None:
        s = load_settings({**BASE, "WEB_SITE_URL": "https://dmbot.example/"})
        self.assertEqual(s.site_url, "https://dmbot.example")


class ServerJobs(unittest.TestCase):
    def test_two_unless_set_and_a_bad_value_is_refused(self) -> None:
        """(#4551: lore reads at once on one server)"""
        self.assertEqual(load_settings(BASE).server_jobs_at_once, 2)
        self.assertEqual(
            load_settings({**BASE, "DMBOT_SERVER_JOBS_AT_ONCE": "5"}).server_jobs_at_once, 5
        )
        for bad in ("0", "21", "x", "-1"):
            with self.assertRaisesRegex(ConfigError, "DMBOT_SERVER_JOBS_AT_ONCE"):
                load_settings({**BASE, "DMBOT_SERVER_JOBS_AT_ONCE": bad})


class LoreReadsPerDay(unittest.TestCase):
    def test_twenty_unless_set_and_outside_1_to_500_is_a_start_up_error(self) -> None:
        """(#4582: the day's document reads a server, so the test server can raise it)"""
        self.assertEqual(load_settings(BASE).lore_reads_per_day, 20)
        self.assertEqual(
            load_settings({**BASE, "DMBOT_LORE_READS_PER_DAY": "60"}).lore_reads_per_day, 60
        )
        for bad in ("0", "501", "x", "-3"):
            with self.assertRaisesRegex(ConfigError, "DMBOT_LORE_READS_PER_DAY"):
                load_settings({**BASE, "DMBOT_LORE_READS_PER_DAY": bad})
