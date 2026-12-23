"""Application entry point ported from the startup responsibilities in Main.hx."""

from pathlib import Path

import os
import re
import sys
import json

import pygame
from pygame._sdl2.video import Renderer, Texture, Window

from funkin.data.song.SongRegistry import SongRegistry
from funkin.play.PlayState import LANE_KEYS, PlayState, SCREEN_HEIGHT, SCREEN_WIDTH
from funkin.save.Preferences import Preferences
from funkin.ui.options.FunkinSoundTray import VolumeTray
from funkin.ui.credits.CreditsState import CreditsState
from funkin.ui.charselect.CharSelectState import CharSelectState
from funkin.ui.freeplay.FreeplayState import FreeplayState
from funkin.ui.mainmenu.MainMenuState import MainMenuState
from funkin.ui.options.OptionsState import OptionsState
from funkin.ui.story.StoryMenuState import StoryMenuState
from funkin.ui.title.TitleState import TitleState
from funkin.ui.transition.StickerSubState import StickerTransition
from funkin.util.AudioManager import AudioManager


def choose_chart_file() -> Path | None:
    try:
        import tkinter
        from tkinter import filedialog
    except ImportError as error:
        raise RuntimeError(
            "The chart file picker is unavailable in this Python installation."
        ) from error

    try:
        root = tkinter.Tk()
    except tkinter.TclError as error:
        raise RuntimeError("Could not open the chart file picker.") from error

    try:
        root.withdraw()
        root.attributes("-topmost", True)
        selected_path = filedialog.askopenfilename(
            parent=root,
            title="Select a chart",
            filetypes=(
                ("Supported charts", "*.json *.osu *.sm *.ssc"),
                ("All files", "*.*"),
            ),
        )
    except tkinter.TclError as error:
        raise RuntimeError("Could not open the chart file picker.") from error
    finally:
        root.destroy()

    return Path(selected_path) if selected_path else None


def run(
    chart_path: Path | None = None,
    metadata_path: Path | None = None,
    difficulty: str = "normal",
) -> int:
    song = (
        SongRegistry.load_local_chart(
            chart_path,
            metadata_path=metadata_path,
            difficulty=difficulty,
        )
        if chart_path is not None
        else None
    )

    pygame.init()
    # Polymod: discover/enable mods, then instantiate their script modules.
    from funkin.modding.PolymodHandler import PolymodHandler
    from funkin.modding.module import ModuleHandler
    PolymodHandler.create_mod_root()
    PolymodHandler.load_enabled_mods()
    ModuleHandler.load_module_cache()
    profiler = None
    if os.environ.get("FNF_PROFILE"):  # set FNF_PROFILE=1: prints the slowest functions on exit
        import cProfile
        profiler = cProfile.Profile()
        profiler.enable()
    try:
        window = Window(
            "Friday Night Funkin' Vibe-Slice Engine",
            size=(SCREEN_WIDTH, SCREEN_HEIGHT),
            resizable=True,
        )
        pygame.display.set_mode((1, 1), pygame.HIDDEN)
        if OptionsState.fullscreen:
            window.set_fullscreen(True)
        renderer = Renderer(window, accelerated=1, vsync=False)
        screen = pygame.Surface((SCREEN_WIDTH, SCREEN_HEIGHT)).convert()
        frame_texture = Texture(renderer, (SCREEN_WIDTH, SCREEN_HEIGHT), streaming=True)
        clock = pygame.time.Clock()
        fade_surface = None
        mobile_layout = pygame.display.get_driver() in ("android", "uikit")
        audio = AudioManager()
        tray = VolumeTray(audio)
        debug_font = pygame.font.Font(None, 24)
        main_menu = MainMenuState(audio_manager=audio)
        PlayState.shared_assets = main_menu.assets

        # Boot only loads what every song shares. Stages and characters load per
        # song (see _song_tasks). FNF_PRELOAD_ALL=1 loads everything at boot.
        assets = main_menu.assets
        scratch = pygame.Surface((SCREEN_WIDTH, SCREEN_HEIGHT))

        def _common_tasks() -> list:
            return [
                ("Notes & Strumlines", lambda: (
                    assets._load_atlas("shared:notes"),
                    assets._load_atlas("shared:noteStrumline"),
                    assets.load_image("preload:NOTE_hold_assets"),
                    [assets.draw_sustain_trail(scratch, lane, 0, 0, 64, 0.7) for lane in range(4)],
                )),
                ("Note Splashes & Hold Covers", lambda: (
                    assets._load_atlas("shared:noteSplashes"),
                    [assets._load_atlas("shared:holdCover" + c) for c in ("Purple", "Blue", "Green", "Red")],
                )),
                ("HUD, Popups & Countdown", lambda: (
                    assets.load_image("shared:healthBar"),
                    [assets.load_image(f"shared:ui/countdown/funkin/{n}") for n in ("ready", "set", "go")],
                    [assets.load_image(f"default:ui/popup/funkin/{r}") for r in ("sick", "good", "bad", "shit")],
                    [assets.load_image(f"default:ui/popup/funkin/num{d}") for d in range(10)],
                )),
            ]

        def _warm_stage(s: str) -> None:
            stage_file = assets._find_stage_file(s)
            if stage_file is None:
                return
            stage = json.loads(stage_file.read_text(encoding="utf-8-sig"))
            if not isinstance(stage, dict):
                return
            directory = stage.get("directory", "shared")
            if not isinstance(directory, str) or directory.startswith("Generated By") or ":" in directory:
                directory = "shared"
            for prop in stage.get("props", []):
                if not isinstance(prop, dict):
                    continue
                asset_path = prop.get("assetPath")
                if not isinstance(asset_path, str) or not asset_path or asset_path.startswith("#"):
                    continue
                atlas_path = asset_path if ":" in asset_path else f"{directory}:{asset_path}"
                anim_type = prop.get("animType", "sparrow")
                if prop.get("animations"):
                    if anim_type == "animateatlas":
                        assets._load_animate_asset(atlas_path)
                    elif anim_type == "packer":
                        assets._load_packer_atlas(atlas_path)
                    else:
                        assets._load_atlas(atlas_path)
                else:
                    assets.load_image(asset_path, directory)

        def _warm_char(c: str) -> None:
            resolved = assets._resolve_gameplay_character_id(c)
            defn = assets._load_character_definition(resolved)
            if not defn:
                return
            assets._character_idle_size(resolved, defn)
            rtype = defn.get("renderType")
            apath = defn.get("assetPath")
            if rtype in ("animateatlas", "multianimateatlas") and apath:
                assets._load_animate_asset(apath)
            elif apath:
                assets._load_packer_atlas(apath) if rtype == "packer" else assets._load_atlas(apath)
            for anim in defn.get("animations", []):
                sub = anim.get("assetPath")
                if sub and sub != apath:
                    if rtype in ("animateatlas", "multianimateatlas"):
                        assets._load_animate_asset(sub)
                    elif rtype == "packer":
                        assets._load_packer_atlas(sub)
                    else:
                        assets._load_atlas(sub)

        def _known_ids(kind: str) -> set[str]:
            """Stage or character ids from the base game and every loaded mod."""
            root = assets.asset_root
            dirs = [root / "preload" / "data" / kind]
            dirs += [Path(m) / "data" / kind for m in PolymodHandler.loaded_mod_dirs]
            if root.is_dir():
                dirs += [lib / "data" / kind for lib in root.iterdir() if lib.is_dir()]
            return {p.stem for d in dirs if d.is_dir() for p in d.glob("*.json")}

        known_stages = _known_ids("stages")
        known_chars = _known_ids("characters")

        def _strings(value):
            if isinstance(value, str):
                yield value
            elif isinstance(value, dict):
                for item in value.values():
                    yield from _strings(item)
            elif isinstance(value, (list, tuple)):
                for item in value:
                    yield from _strings(item)

        def _tasks_for(stage_ids, char_ids) -> list:
            tasks = [(f"Stage: {s}", lambda s=s: _warm_stage(s)) for s in sorted(stage_ids)]
            tasks += [(f"Character: {c}", lambda c=c: _warm_char(c)) for c in sorted(char_ids)]
            return tasks

        def _song_tasks(state: PlayState) -> list:
            """This song's stage and characters, plus any its events or scripts name."""
            named: set[str] = set()
            for event in state.song.chart.events:
                named.update(_strings(event.value))
            try:
                variation = None if state.variation == "default" else state.variation
                song_script = PolymodHandler.find_song_script(state._current_song_id(), variation)
                scripts = [
                    song_script.path if song_script else None,
                    PolymodHandler.find_stage_script(state.stage_id),
                ]
                for path in scripts:
                    if path:
                        text = Path(path).read_text(encoding="utf-8-sig", errors="ignore")
                        named.update(re.findall(r"""["']([\w-]+)["']""", text))
            except Exception as error:  # detection is best-effort
                print("Preload script scan skipped: {}".format(error), file=sys.stderr)
            stages = {state.stage_id} | (named & known_stages)
            chars = {
                state.player_character_id,
                state.opponent_character_id,
                state.girlfriend_character_id,
            } | (named & known_chars)
            return _tasks_for(stages, {c for c in chars if c})

        def _run_tasks(tasks: list, title: str, quiet_ms: int = 0) -> None:
            """Run load tasks with a progress bar, hidden for the first quiet_ms."""
            title_font = assets.font(28)
            sub_font = assets.font(18)
            started = pygame.time.get_ticks()
            drawn_at = None
            for idx, (label, fn) in enumerate(tasks):
                pygame.event.pump()
                try:
                    fn()
                except Exception as error:  # it will load on first use instead
                    print("Preload skipped {}: {!r}".format(label, error), file=sys.stderr)
                now = pygame.time.get_ticks()
                last = idx + 1 == len(tasks)
                # Redraw at most ~30 times a second so the bar doesn't slow the load.
                if now - started < quiet_ms or (drawn_at is not None and now - drawn_at < 33 and not last):
                    continue
                drawn_at = now
                screen.fill((10, 12, 24))
                pct = (idx + 1) / len(tasks)
                bar_w, bar_h = 640, 22
                bx, by = (SCREEN_WIDTH - bar_w) // 2, SCREEN_HEIGHT // 2
                pygame.draw.rect(screen, (40, 46, 72), (bx, by, bar_w, bar_h), border_radius=6)
                pygame.draw.rect(screen, (102, 255, 51), (bx, by, max(4, round(bar_w * pct)), bar_h), border_radius=6)
                t_surf = title_font.render(f"{title}... {int(pct * 100)}%", True, (255, 255, 255))
                s_surf = sub_font.render(label, True, (180, 190, 215))
                screen.blit(t_surf, t_surf.get_rect(center=(SCREEN_WIDTH // 2, by - 32)))
                screen.blit(s_surf, s_surf.get_rect(center=(SCREEN_WIDTH // 2, by + bar_h + 24)))
                frame_texture.update(screen)
                renderer.clear()
                renderer.blit(frame_texture)
                renderer.present()

        boot_tasks = _common_tasks()
        if os.environ.get("FNF_PRELOAD_ALL"):
            boot_tasks += _tasks_for(known_stages, known_chars)
        boot_started = pygame.time.get_ticks()
        _run_tasks(boot_tasks, "Preloading")
        print("[preload] boot: {} ms".format(pygame.time.get_ticks() - boot_started))
        freeplay = None
        story_menu = None
        options_menu = None
        credits_menu = None
        charselect = None
        stickers = StickerTransition(main_menu.assets, audio)
        title_state = TitleState(audio) if song is None else None
        active_menu = "title" if song is None else None
        play_state = (
            PlayState(song, mobile_layout=mobile_layout, audio_manager=audio)
            if song
            else None
        )
        if title_state is not None:
            # Warm the main menu's asset/scaling caches now, so its first real
            # frame after the title doesn't hitch (set False if the menu's
            # intro animation starts too early because of this).
            WARM_MAIN_MENU = True
            if WARM_MAIN_MENU:
                try:
                    main_menu.draw(
                        pygame.Surface(screen.get_size()), pygame.time.get_ticks()
                    )
                except Exception as error:  # warm-up only; never block startup
                    print("Main menu warm-up skipped: {}".format(error), file=sys.stderr)
            title_state.start(pygame.time.get_ticks())
        if play_state is not None:
            _run_tasks(_song_tasks(play_state), "Loading Song", quiet_ms=150)
            play_state.start(pygame.time.get_ticks())

        transition = {
            "mode": "in",
            "started_at": pygame.time.get_ticks(),
            "style": "fade",  # "fade" black wipe | "menu" main-menu exit (no wipe) | "stickers"
        }
        pending_menu: str | None = None
        last_view: str | None = None

        def begin_menu_transition(
            target: str, now_tick: int, style: str = "fade", sticker_pack: str | None = None
        ) -> None:
            nonlocal pending_menu
            if transition["mode"] == "out":
                return
            if style == "stickers":
                stickers.cover(now_tick, sticker_pack, screen.get_size())
                if not stickers.available:  # no sticker assets: plain fade
                    style = "fade"
            pending_menu = target
            transition["style"] = style
            transition["mode"] = "out"
            transition["started_at"] = now_tick

        # Story-mode campaign state, mirroring PlayState.hx campaign handling:
        # the playlist of song ids for the selected week and the running total.
        campaign_playlist: list[str] = []
        campaign_score = 0
        story_difficulty = "normal"

        def create_play_state(selected_song, now_tick: int) -> PlayState:
            candidate = PlayState(
                selected_song,
                mobile_layout=mobile_layout,
                audio_manager=audio,
                playlist_songs=campaign_playlist,
                campaign_score=campaign_score,
            )
            _run_tasks(_song_tasks(candidate), "Loading Song", quiet_ms=150)
            candidate.start(pygame.time.get_ticks())
            return candidate

        def reload_story_song(song_id: str, previous: PlayState):
            """Load the next song in the story week, keeping difficulty.

            Mirrors PlayState.hx endSong() -> loadPlayState(nextSong) which
            carries isStoryMode, the remaining playlist, and campaign score.
            """
            if story_menu is None:
                return None
            # select_song() stores the song as pending; do NOT read
            # story_menu.pending_song here, that property consumes it.
            song = story_menu.select_song(song_id)
            if song is None:
                raise ValueError("Missing chart for {}".format(song_id))
            return story_menu

        running = True
        while running:
            now_tick = pygame.time.get_ticks()
            for event in pygame.event.get():
                if event.type == pygame.QUIT:
                    running = False
                    continue

                if event.type == pygame.WINDOWFOCUSLOST:
                    if (
                        play_state is not None
                        and Preferences.get("autoPause")
                        and getattr(play_state, "phase", "") == "playing"
                    ):
                        play_state.handle_keydown(pygame.K_ESCAPE, pygame.time.get_ticks())
                    continue
                if event.type == pygame.KEYDOWN:
                    typing = (
                        play_state is None
                        and active_menu == "options"
                        and options_menu is not None
                        and options_menu.captures_keys
                    )
                    if (
                        not typing
                        and not (play_state is not None and event.key in LANE_KEYS)
                        and tray.handle_key(event.key, pygame.time.get_ticks())
                    ):
                        continue

                if transition["mode"] == "out":
                    continue

                if play_state is not None:
                    if event.type == pygame.KEYDOWN:
                        play_state.handle_keydown(
                            event.key, pygame.time.get_ticks()
                        )
                    elif event.type == pygame.KEYUP:
                        play_state.handle_keyup(event.key, pygame.time.get_ticks())
                    elif event.type == pygame.FINGERDOWN:
                        play_state.handle_pointer_down(
                            (
                                "finger",
                                int(event.touch_id),
                                int(event.finger_id),
                            ),
                            event.x * screen.get_width(),
                            event.y * screen.get_height(),
                            pygame.time.get_ticks(),
                        )
                    elif event.type == pygame.FINGERUP:
                        play_state.handle_pointer_up(
                            (
                                "finger",
                                int(event.touch_id),
                                int(event.finger_id),
                            )
                        )
                    elif event.type == pygame.MOUSEBUTTONDOWN:
                        if event.button == 1 and not getattr(event, "touch", False):
                            play_state.handle_pointer_down(
                                ("mouse", event.button, 0),
                                event.pos[0],
                                event.pos[1],
                                pygame.time.get_ticks(),
                            )
                    elif event.type == pygame.MOUSEBUTTONUP:
                        if event.button == 1 and not getattr(event, "touch", False):
                            play_state.handle_pointer_up(
                                ("mouse", event.button, 0)
                            )
                elif active_menu == "title" and title_state is not None:
                    action = title_state.handle_event(event, now_tick)
                    if action == "quit":
                        running = False
                elif active_menu == "freeplay" and freeplay is not None:
                    selected_song = freeplay.handle_event(event)
                    # Leaving freeplay is handled after the event loop, since
                    # the exit finishes during draw() and not on an input event.
                    if selected_song is not None and not freeplay.return_to_menu:
                        campaign_playlist, campaign_score = [], 0  # not a story week
                        try:
                            play_state = create_play_state(selected_song, now_tick)
                        except (OSError, ValueError, pygame.error) as error:
                            freeplay.error_message = str(error)
                elif active_menu == "charselect" and charselect is not None:
                    charselect.handle_event(event)
                elif active_menu == "story" and story_menu is not None:
                    story_menu.handle_event(event)
                    if story_menu.return_to_menu:
                        begin_menu_transition("main", now_tick)
                    selected_song = story_menu.pending_song
                    if selected_song is not None:
                        try:
                            campaign_playlist = list(story_menu.selected_level["songs"])
                            campaign_score = 0
                            play_state = create_play_state(selected_song, now_tick)
                        except (OSError, ValueError, pygame.error) as error:
                            story_menu.error_message = str(error)
                elif active_menu == "options" and options_menu is not None:
                    action = options_menu.handle_event(event)
                    if action == "back":
                        begin_menu_transition("main", now_tick)
                elif action == "toggle_fullscreen":
                    if OptionsState.fullscreen:
                        window.set_fullscreen(True)
                    else:
                        window.set_windowed()
                elif active_menu == "credits" and credits_menu is not None:
                    credits_menu.handle_event(event)
                    if credits_menu.return_to_menu:
                        begin_menu_transition("main", now_tick)
                elif active_menu == "main" and main_menu is not None:
                    action = main_menu.handle_event(event)
                    if action == "storymode":
                        try:
                            story_menu = StoryMenuState()
                        except (OSError, UnicodeError, ValueError, TypeError) as error:
                            main_menu.error_message = str(error)
                        else:
                            main_menu.start_exit(now_tick)
                            begin_menu_transition("story", now_tick, "menu")
                    elif action == "freeplay":
                        try:
                            freeplay = FreeplayState()
                            freeplay.audio_manager = audio  # scroll/confirm/rank-slam sounds + previews
                        except (OSError, UnicodeError, ValueError) as error:
                            main_menu.error_message = str(error)
                        else:
                            main_menu.start_exit(now_tick)
                            begin_menu_transition("freeplay", now_tick, "menu")
                    elif action == "options":
                        options_menu = OptionsState()
                        main_menu.start_exit(now_tick)
                        begin_menu_transition("options", now_tick, "menu")
                    elif action == "credits":
                        try:
                            credits_menu = CreditsState(audio_manager=audio)
                        except (OSError, UnicodeError, ValueError, TypeError) as error:
                            main_menu.error_message = str(error)
                        else:
                            main_menu.start_exit(now_tick)
                            begin_menu_transition("credits", now_tick, "menu")
                    elif action == "open_chart":
                        try:
                            selected_chart = choose_chart_file()
                            if selected_chart is not None:
                                selected_song = SongRegistry.load_local_chart(
                                    selected_chart,
                                    metadata_path=metadata_path,
                                    difficulty=difficulty,
                                )
                                play_state = create_play_state(
                                    selected_song, pygame.time.get_ticks()
                                )
                        except (
                            OSError,
                            UnicodeError,
                            ValueError,
                            TypeError,
                            RuntimeError,
                            pygame.error,
                        ) as error:
                            main_menu.error_message = str(error)
                    elif action == "quit":
                        running = False

            if (
                active_menu == "freeplay"
                and freeplay is not None
                and play_state is None
                and freeplay.return_to_menu
            ):
                # Freeplay's exit tween has played out over the main menu, so
                # switch straight to it: no black fade, nothing left to hide.
                freeplay = None
                title_state = None
                audio.play_menu_music(now_tick)  # leave the song preview behind
                active_menu = "main"
                last_view = "main"
            if (
                active_menu == "freeplay"
                and freeplay is not None
                and play_state is None
                and freeplay.charselect_ready
            ):
                # FreeplayState.transitionToCharSelect(): capsules/gradient/fade are done.
                charselect = CharSelectState(freeplay.assets, audio, freeplay.character)
                active_menu = "charselect"
                last_view = "charselect"
            if active_menu == "charselect" and charselect is not None and charselect.done:
                # CharSelectSubState.goToFreeplay(): back with the picked (or remembered) character.
                freeplay.reenter_from_char_select(charselect.result or charselect.remembered)
                charselect = None
                audio.play_menu_music(now_tick)
                active_menu = "freeplay"
                last_view = "freeplay"
            if play_state is not None and play_state.return_to_menu_requested:
                # Story mode: advance to the next song in the playlist
                # (PlayState.hx endSong() -> loadPlayState with next song).
                next_song_id = play_state.next_song_id
                if next_song_id is not None:
                    # Playlist advances: finished song drops off the front, the
                    # campaign score carries forward (PlayState.hx campaignScore).
                    campaign_playlist = list(play_state.playlist_songs[1:])
                    campaign_score = play_state.total_score
                    try:
                        story_menu = reload_story_song(next_song_id, play_state)
                    except (OSError, ValueError, pygame.error) as error:
                        print(f"[story] failed to load next song '{next_song_id}': {error!r}")
                        if story_menu is not None:
                            story_menu.error_message = str(error)
                        begin_menu_transition("story", now_tick)
                    else:
                        song = story_menu.pending_song
                        if song is not None:
                            play_state = create_play_state(
                                song, pygame.time.get_ticks()
                            )
                        else:
                            begin_menu_transition("story", now_tick)
                else:
                    target_menu = (
                        active_menu
                        if active_menu in ("story", "freeplay")
                        else "main"
                    )
                    pack = getattr(getattr(play_state.song, "play_data", None), "sticker_pack", None)
                    begin_menu_transition(target_menu, now_tick, "stickers", pack)
            if play_state is not None and play_state.quit_requested:
                running = False
            if not running:
                break

            now_tick = pygame.time.get_ticks()
            audio.update(now_tick)
            if title_state is not None and active_menu == "title":
                action = title_state.update(now_tick)
                if action == "main_menu":
                    begin_menu_transition("main", now_tick)
            if play_state is not None:
                play_state.update(now_tick)
                play_state.draw(screen, now_tick)
            elif active_menu == "title" and title_state is not None:
                title_state.draw(screen, now_tick)
            elif active_menu == "freeplay" and freeplay is not None:
                exiting = freeplay.exiting
                if exiting:
                    # Backing out: render the main menu first so it shows
                    # underneath the freeplay elements as they move away.
                    main_menu.draw(screen, now_tick)
                freeplay.draw(screen, now_tick, underlay=exiting)
            elif active_menu == "charselect" and charselect is not None:
                charselect.draw(screen, now_tick)
            elif active_menu == "story" and story_menu is not None:
                story_menu.draw(screen, now_tick)
            elif active_menu == "options" and options_menu is not None:
                options_menu.draw(screen, now_tick)
            elif active_menu == "credits" and credits_menu is not None:
                credits_menu.update(now_tick)
                if credits_menu.return_to_menu:
                    begin_menu_transition("main", now_tick)
                credits_menu.draw(screen, now_tick)
            elif active_menu == "main" and main_menu is not None:
                main_menu.draw(screen, now_tick)

            wipe = freeplay.charselect_wipe if active_menu == "freeplay" and freeplay is not None else None
            if wipe is not None and play_state is None:
                # exitMoversCharSel gradient (y 720 -> -720, expoIn, wait 0.1) + fadeShader quadIn to black
                seconds = wipe * 0.9
                gradient = freeplay.assets.load_image("preload:freeplay/transitionGradient")
                rise = min(1.0, max(0.0, (seconds - 0.1) / 0.8))
                if gradient is not None and rise > 0:
                    gradient = pygame.transform.scale(gradient, (screen.get_width(), 720))
                    screen.blit(gradient, (0, round(720 - 1440 * (0.0 if rise <= 0 else 2 ** (10 * (rise - 1))))))
                shade = min(1.0, seconds / 0.8) ** 2
                if fade_surface is None or fade_surface.get_size() != screen.get_size():
                    fade_surface = pygame.Surface(screen.get_size())
                    fade_surface.fill((0, 0, 0))
                fade_surface.set_alpha(round(255 * shade))
                screen.blit(fade_surface, (0, 0))
            stickers.draw(screen, now_tick)
            current_view = "game" if play_state is not None else active_menu
            if current_view != last_view:
                if transition["mode"] is None:
                    transition["mode"] = "in"
                    transition["started_at"] = now_tick
                last_view = current_view

            elapsed = max(0, now_tick - transition["started_at"])
            progress = min(1.0, elapsed / 400.0)
            style = transition["style"]
            if style == "stickers" and transition["mode"] == "out":
                progress = 1.0 if stickers.covered else 0.0
            elif style == "stickers" and transition["mode"] == "in":
                progress = 1.0 if stickers.done else 0.0  # stickers peel off over the new view
            if style != "fade" and transition["mode"] is not None:
                fade_alpha = 0
            elif transition["mode"] == "out":
                fade_alpha = round(progress * 255)
            elif transition["mode"] == "in":
                fade_alpha = round((1.0 - progress) * 255)
            else:
                fade_alpha = 0
            if fade_alpha > 0:
                if fade_surface is None or fade_surface.get_size() != screen.get_size():
                    fade_surface = pygame.Surface(screen.get_size())
                    fade_surface.fill((0, 0, 0))
                fade_surface.set_alpha(fade_alpha)
                screen.blit(fade_surface, (0, 0))
            tray.draw(screen, now_tick)
            debug_mode = Preferences.get("debugDisplay")
            if debug_mode != "Off":
                lines = ["FPS: {:.0f}".format(clock.get_fps())]
                if debug_mode == "Advanced":
                    lines.append("Frame: {} ms".format(clock.get_time()))
                    lines.append("View: {}".format("game" if play_state is not None else active_menu))
                    lines.append("Offset: {} ms".format(int(Preferences.get("globalOffset"))))
                rendered = [debug_font.render(line, True, (255, 255, 255)) for line in lines]
                panel = pygame.Surface(
                    (max(r.get_width() for r in rendered) + 16, sum(r.get_height() for r in rendered) + 12),
                    pygame.SRCALPHA,
                )
                panel.fill((0, 0, 0, round(255 * Preferences.get("debugDisplayBGOpacity") / 100)))
                y = 6
                for line_surface in rendered:
                    panel.blit(line_surface, (8, y))
                    y += line_surface.get_height()
                screen.blit(panel, (6, 6))
            frame_texture.update(screen)
            renderer.clear()
            renderer.blit(frame_texture)
            renderer.present()

            if progress >= 1.0 and transition["mode"] == "out":
                target = pending_menu
                pending_menu = None
                returning_from_game = play_state is not None
                if returning_from_game:
                    play_state = None
                    audio.stop()
                    audio.play_menu_music(now_tick)
                if target == "main":
                    if returning_from_game:
                        main_menu = MainMenuState(audio_manager=audio)
                    if active_menu == "story":
                        story_menu = None
                    elif active_menu == "freeplay":
                        freeplay = None
                    elif active_menu == "options":
                        options_menu = None
                    elif active_menu == "credits":
                        credits_menu = None
                        main_menu = MainMenuState(audio_manager=audio)
                    title_state = None
                    active_menu = "main"
                elif target is not None:
                    active_menu = target
                transition["started_at"] = now_tick
                if style == "stickers":
                    stickers.reveal(now_tick)
                    transition["mode"] = "in"
                elif style == "menu":  # items already faded; the new menu plays its own intro
                    transition["mode"] = None
                    transition["style"] = "fade"
                    last_view = "game" if play_state is not None else active_menu
                else:
                    transition["mode"] = "in"
            elif progress >= 1.0 and transition["mode"] == "in":
                transition["mode"] = None
                transition["style"] = "fade"
            clock.tick(Preferences.frame_limit())
    finally:
        if profiler is not None:
            import pstats
            profiler.disable()
            print("\n=== FNF_PROFILE: top 35 by own time ===")
            pstats.Stats(profiler).sort_stats("tottime").print_stats(35)
        pygame.quit()
    return 0