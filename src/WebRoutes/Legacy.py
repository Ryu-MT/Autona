"""The legacy routes and Socket.IO events (/score, /scoreboard<N>-*,
/update-*, /get-*, /load-*, ... , /states): deprecated and frozen, kept for
existing OBS / Stream Deck setups."""

import html

import orjson
from flask import abort, request, send_file
from loguru import logger

from ..core.CountryCatalog import CountryCatalog
from .. import AutonaWebOperations as WebOps


def register(app, ws_on, WebServer):
    # ------------------------------------------------------------------
    # DEPRECATED legacy routes (/program-state, /score, /scoreboard<N>-*,
    # /update-*, /get-*, /load-*, ... , /states): all of this module, and
    # /program-state in AutonaWebServer.py.
    # The canonical external-control API is /api/v1/ (src/AutonaApiV1.py,
    # ADR-001). These legacy routes are kept unchanged for existing OBS /
    # Stream Deck setups, are frozen (no new routes here), and are scheduled
    # for removal in v2.0. Do not change their behavior.
    # (Exception: error text is sent as text/plain + nosniff, against
    # reflected XSS -- see get_thumbnail.)
    # The one exception: bad input answers 400 INVALID_ARGUMENT (the
    # InvalidInput handler, AutonaWebServer.py).
    # /api/designer/* (Designer.py) and the static-file routes (Files.py)
    # are NOT part of the deprecation.
    # ------------------------------------------------------------------
    @app.route('/score', methods=['POST'])
    def post_score():
        tooLarge = WebServer._legacy_body_too_large()
        if tooLarge is not None:
            return tooLarge
        return WebOps.post_score(request.get_data())

    @ws_on('score')
    def ws_post_score(message):
        WebServer.ws_emit('score', WebOps.post_score(message))

    # Ticks score of Team specified up by 1 point
    @app.route('/scoreboard<scoreboardNumber>-team<team>-scoreup')
    def team_scoreup(scoreboardNumber, team):
        return WebOps.team_scoreup(scoreboardNumber, team)

    @ws_on('team_scoreup')
    def ws_team_scoreup(message):
        info = orjson.loads(message)
        WebServer.ws_emit('team_scoreup',
             WebOps.team_scoreup(info.get("scoreboardNumber", "1"), info.get("team")))

    # Ticks score of Team specified down by 1 point
    @app.route('/scoreboard<scoreboardNumber>-team<team>-scoredown')
    def team_scoredown(scoreboardNumber, team):
        return WebOps.team_scoredown(scoreboardNumber, team)

    @ws_on('team_scoredown')
    def ws_team_scoredown(message):
        info = orjson.loads(message)
        WebServer.ws_emit('team_scoredown',
             WebOps.team_scoredown(info.get("scoreboardNumber", "1"), info.get("team")))

    # Set color of team
    @app.route('/scoreboard<scoreboardNumber>-team<team>-color-<color>')
    def team_color(scoreboardNumber, team, color):
        return WebOps.team_color(scoreboardNumber, team, "#" + color)

    @ws_on('team_color')
    def ws_team_color(message):
        info = orjson.loads(message)
        WebServer.ws_emit('team_scoredown',
             WebOps.team_color(info.get("scoreboardNumber", "1"), info.get("team"), "#" + info.get("color")))

    # ── Crewbattle (board 3) member controls ──
    # Bump a crew member's remaining stock up/down by 1.
    @app.route('/scoreboard<scoreboardNumber>-crew-member<team>-<member>-stockup')
    def crew_member_stockup(scoreboardNumber, team, member):
        return WebOps.crew_member_stock(scoreboardNumber, team, member, 1)

    @app.route('/scoreboard<scoreboardNumber>-crew-member<team>-<member>-stockdown')
    def crew_member_stockdown(scoreboardNumber, team, member):
        return WebOps.crew_member_stock(scoreboardNumber, team, member, -1)

    @ws_on('crew_member_stock')
    def ws_crew_member_stock(message):
        info = orjson.loads(message)
        WebServer.ws_emit('crew_member_stock',
             WebOps.crew_member_stock(
                 info.get("scoreboardNumber", "3"), info.get("team"),
                 info.get("member"), info.get("change", 1)))

    # Set which crew member is currently in (0 = none).
    @app.route('/scoreboard<scoreboardNumber>-crew-active<team>-<member>')
    def crew_set_active(scoreboardNumber, team, member):
        return WebOps.crew_set_active(scoreboardNumber, team, member)

    @ws_on('crew_set_active')
    def ws_crew_set_active(message):
        info = orjson.loads(message)
        WebServer.ws_emit('crew_set_active',
             WebOps.crew_set_active(
                 info.get("scoreboardNumber", "3"), info.get("team"),
                 info.get("member")))


    @app.route('/scoreboard<scoreboardNumber>-get')
    def get_route(scoreboardNumber):
        return WebOps.get_scoreboard(scoreboardNumber)

    # Dynamic endpoint to allow flexible sets of information
    # Ex. http://192.168.1.2:5107/set?best-of=5
    #
    # Test Scenario that was used
    # Ex. http://192.168.4.34:5107/set?best-of=5&phase=Top 32&match=Winners Finals
    @app.route('/scoreboard<scoreboardNumber>-set')
    def set_route(scoreboardNumber):
        return WebOps.set_route(
            scoreboardNumber,
            bestOf=request.args.get('best-of'),
            phase=request.args.get('phase'),
            pool=request.args.get('pool'),
            match=request.args.get('match'),
            players=request.args.get('players'),
            characters=request.args.get('characters'),
            losers=request.args.get('losers'),
            team=request.args.get('team'),
            teamName=request.args.get('teamName')
        )

    # Toggle a scoreboard field's visibility (Web UI eye menu). Body:
    # {"option": "show_twitter"-style key, "value": bool}. Mirrors the
    # desktop eye menu into SettingsManager + StateManager on every board.
    @app.post('/display-option')
    def post_display_option():
        tooLarge = WebServer._legacy_body_too_large()
        if tooLarge is not None:
            return tooLarge
        try:
            body = orjson.loads(request.get_data())
        except orjson.JSONDecodeError:
            raise WebOps.InvalidInput("body must be a JSON object") from None
        return WebOps.set_display_option(body)

    @ws_on('set')
    def ws_set_route(message):
        parsed = orjson.loads(message)
        WebServer.ws_emit('set', WebOps.set_route(
            parsed.get("scoreboardNumber", "1"),
            bestOf=parsed.get('best_of'),
            phase=parsed.get('phase'),
            pool=parsed.get('pool'),
            match=parsed.get('match'),
            players=parsed.get('players'),
            characters=parsed.get('characters'),
            losers=parsed.get('losers'),
            team=parsed.get('team')
        ))

    # Set player data (core since ADR-005 S3e-4, so it works headless too)
    @app.post('/scoreboard<scoreboardNumber>-update-team-<team>-<player>')
    def set_team_data(scoreboardNumber, team, player):
        tooLarge = WebServer._legacy_body_too_large()
        if tooLarge is not None:
            return tooLarge
        data = request.get_json()
        return WebOps.set_team_data(scoreboardNumber, team, player, data)

    @ws_on('update_team')
    def ws_set_team_data(message):
        data = orjson.loads(message)
        WebServer.ws_emit('update_team',
             WebOps.set_team_data(
                 data.get("scoreboardNumber", "1"),
                 data.get("team"),
                 data.get("player"),
                 data
            ))

    @app.post('/update-commentary-<caster>')
    def set_commentary_data(caster):
        tooLarge = WebServer._legacy_body_too_large()
        if tooLarge is not None:
            return tooLarge
        data = request.get_json()
        return WebOps.set_commentary_data(caster, data)

    @ws_on('update_commentary')
    def ws_set_commentary_data(message):
        data = orjson.loads(message)
        WebServer.ws_emit('update_commentary',
            WebOps.set_commentary_data(
                data.get("commentator"),
                data
            ))
        
    # Set game
    @app.post('/update-game')
    def set_game():
        tooLarge = WebServer._legacy_body_too_large()
        if tooLarge is not None:
            return tooLarge
        data = request.get_json()
        return WebOps.set_game(data)
    
    @ws_on('update_game')
    def ws_set_game_data(message):
        if type(message) in {str, bytes}:
            data = orjson.loads(message)
        else:
            data = message

        WebServer.ws_emit('update_game',
            WebOps.set_game(
                data
            ))

    # Get games
    @app.route('/games')
    def get_games():
        return WebOps.get_games()

    @ws_on('games')
    def ws_get_games(message):
        WebServer.ws_emit('games', WebOps.get_games(), json=True)

    # Get current game
    @app.route('/current-game')
    def get_current_game():
        return WebOps.get_current_game()

    @ws_on('current_game')
    def ws_get_current_game(message):
        WebServer.ws_emit('get_current_game', WebOps.get_current_game(), json=True)

    # Get match and phase names
    @app.route('/match-names')
    def get_match_names():
        return WebOps.get_match_names()

    @ws_on('match_names')
    def ws_get_match_names(message):
        WebServer.ws_emit('match_names', WebOps.get_match_names(), json=True)

    # Get characters
    @app.route('/characters')
    def get_characters():
        return WebOps.get_characters()

    # Stays on the class: ws_game_changed (which the shells connect to their
    # game-change signal, bootstrap.wire_web_server) calls it by name.
    ws_on('characters')(WebServer.ws_get_characters)

    # Get variants
    @app.route('/variants')
    def get_variants():
        return WebOps.get_variants()

    @ws_on('variants')
    def ws_get_variants(message):
        WebServer.ws_emit('variants', WebOps.get_variants(), json=True)

    # Swaps teams
    @app.route('/scoreboard<scoreboardNumber>-swap-teams')
    def swap_teams(scoreboardNumber):
        return WebOps.swap_teams(scoreboardNumber)

    @ws_on('swap_teams')
    def ws_swap_teams(message):
        info = orjson.loads(message)
        WebServer.ws_emit('swap_teams', WebOps.swap_teams(
            info.get("scoreboardNumber", "1")))

    # Are the teams currently swapped?
    @app.route('/scoreboard<scoreboardNumber>-get-swap')
    def get_swap(scoreboardNumber):
        return WebOps.get_swap(scoreboardNumber)

    @ws_on('get_swap')
    def ws_get_swap(message):
        info = orjson.loads(message)
        WebServer.ws_emit('get_swap', WebOps.get_swap(
            info.get("scoreboardNumber", "1")))

    # Opens Set Selector Window (a shell operation: the desktop's, 503
    # headless -- ADR-005 S3e-9)
    @app.route('/scoreboard<scoreboardNumber>-open-set')
    def open_sets(scoreboardNumber):
        return WebOps.open_sets(scoreboardNumber)

    @ws_on('open_set')
    def ws_open_sets(message):
        info = orjson.loads(message)
        WebServer.ws_emit('open_set', WebOps.open_sets(
            info.get("scoreboardNumber", "1")))

    # Pulls Current Stream Set
    @app.route('/scoreboard<scoreboardNumber>-pull-stream')
    def pull_stream_set(scoreboardNumber):
        return WebOps.pull_stream_set(scoreboardNumber)

    @ws_on('pull_stream')
    def ws_pull_stream_set(message):
        info = orjson.loads(message)
        WebServer.ws_emit('pull_stream', WebOps.pull_stream_set(
            info.get("scoreboardNumber", "1")))

    # Resubmits Call for Recent Sets
    @app.route('/scoreboard<scoreboardNumber>-stats-recent-sets')
    def stats_recent_sets(scoreboardNumber):
        return WebOps.stats_recent_sets(scoreboardNumber)

    @ws_on('stats_recent_sets')
    def ws_stats_recent_sets(message):
        info = orjson.loads(message)
        WebServer.ws_emit('stats_recent_sets',
             WebOps.stats_recent_sets(info.get("scoreboardNumber", "1")))

    # Resubmits Call for Upset Factor
    @app.route('/scoreboard<scoreboardNumber>-stats-upset-factor')
    def stats_upset_factor(scoreboardNumber):
        return WebOps.stats_upset_factor(scoreboardNumber)

    @ws_on('stats_upset_factor')
    def ws_stats_upset_factor(message):
        info = orjson.loads(message)
        WebServer.ws_emit('stats_upset_factor',
             WebOps.stats_upset_factor(info.get("scoreboardNumber", "1")))

    # Resubmits Call for Last Sets
    @app.route('/scoreboard<scoreboardNumber>-stats-last-sets-<player>')
    def stats_last_sets(scoreboardNumber, player):
        return WebOps.stats_last_sets(scoreboardNumber, player)

    @ws_on('stats_last_sets')
    def ws_stats_last_sets(message):
        info = orjson.loads(message)
        WebServer.ws_emit('stats_last_sets',
             WebOps.stats_last_sets(info.get("scoreboardNumber", "1"), info.get("player")))

   # Resubmits Call for History Sets
    @app.route('/scoreboard<scoreboardNumber>-stats-history-sets-<player>')
    def stats_history_sets(scoreboardNumber, player):
        return WebOps.stats_history_sets(scoreboardNumber, player)

    @ws_on('stats_history_sets')
    def ws_stats_history_sets(message):
        info = orjson.loads(message)
        WebServer.ws_emit('stats_history_sets',
             WebOps.stats_history_sets(info.get("scoreboardNumber", "1"), info.get("player")))

    # Resets scores
    @app.route('/scoreboard<scoreboardNumber>-reset-scores')
    def reset_scores(scoreboardNumber):
        return WebOps.reset_scores(scoreboardNumber)

    @ws_on('reset_scores')
    def ws_reset_scores(message):
        info = orjson.loads(message)
        WebServer.ws_emit('reset_scores',
             WebOps.reset_scores(info.get("scoreboardNumber", "1")))

    # Resets scores, match, phase, and losers status
    @app.route('/scoreboard<scoreboardNumber>-reset-match')
    def reset_match(scoreboardNumber):
        return WebOps.reset_match(scoreboardNumber)

    @ws_on('reset_match')
    def ws_reset_match(message):
        info = orjson.loads(message)
        WebServer.ws_emit('reset_match',
             WebOps.reset_match(info.get("scoreboardNumber", "1")))

    # Resets scores, match, phase, and losers status
    @app.route('/scoreboard<scoreboardNumber>-reset-players')
    def reset_players(scoreboardNumber):
        return WebOps.reset_players(scoreboardNumber)

    @ws_on('reset_players')
    def ws_reset_players(message):
        info = orjson.loads(message)
        WebServer.ws_emit('reset_players',
             WebOps.reset_players(info.get("scoreboardNumber", "1")))

    # Resets all values
    @app.route('/scoreboard<scoreboardNumber>-clear-all')
    def clear_all(scoreboardNumber):
        return WebOps.clear_all(scoreboardNumber)

    @ws_on('clear_all')
    def ws_clear_all(message):
        info = orjson.loads(message)
        WebServer.ws_emit('clear_all',
             WebOps.clear_all(info.get("scoreboardNumber", "1")))
        
    # Get thumbnail (a shell operation: the desktop's, 503 headless --
    # ADR-005 S3e-9)
    @app.route('/scoreboard<scoreboardNumber>-get-thumbnail-<fileFormat>')
    def get_thumbnail(scoreboardNumber, fileFormat):
        if fileFormat.lower() in ["png", "jpg"]:
            result = WebOps.get_thumbnail(scoreboardNumber, fileFormat.lower())
            if result:
                return send_file(result, mimetype=f"image/{fileFormat.lower()}")
            else:
                return WebServer._plain(
                    "An error has occured, please check Autona logs for more information")
        else:
            return WebServer._plain(f"File format {fileFormat} not recognized")

    # Get the sets to be played
    @app.route('/get-sets')
    def get_sets():
        return WebOps.get_sets(request.args)

    @ws_on('get_sets')
    def ws_get_sets(message):
        WebServer.ws_emit('get_sets', WebOps.get_sets(orjson.loads(message)))
        
    # Loads info on a match
    @app.route('/get-match-<setId>')
    def get_match(setId):
        return WebOps.get_match(setId)

    @ws_on('get_match')
    def ws_get_match(message):
        info = orjson.loads(message)
        WebServer.ws_emit('get_match', WebOps.get_match(info.get("setId")))

    # Get the commentators
    @app.route('/get-comms')
    def get_comms():
        return WebOps.get_comms()

    @ws_on('get_comms')
    def ws_get_comms():
        WebServer.ws_emit('get_comms', WebOps.get_comms())

    # Loads a set remotely by providing a set ID to pull from the data provider
    @app.route('/scoreboard<scoreboardNumber>-load-set')
    def load_set(scoreboardNumber):
        if request.args.get('no-mains') is not None:
            return WebOps.load_set(scoreboardNumber, request.args.get("set"), no_mains=True)
        else:
            return WebOps.load_set(scoreboardNumber, request.args.get("set"))

    @ws_on('load_set')
    def ws_load_set(message):
        info = orjson.loads(message)
        if info.get('no-mains') is not None:
            WebServer.ws_emit('load_set', WebOps.load_set(
                info.get("scoreboardNumber", "1"), info.get("set"), no_mains=True))
        else:
            WebServer.ws_emit('load_set', WebOps.load_set(
                info.get("scoreboardNumber", "1"), info.get("set")))

    # Loads a set remotely by providing a set ID to pull from the data provider
    @app.route('/scoreboard<scoreboardNumber>-get-set')
    def get_set(scoreboardNumber):
        return WebOps.get_set(scoreboardNumber)

    @ws_on('get_set')
    def ws_get_set(message):
        WebServer.ws_emit('get_set', WebOps.get_set(
            orjson.loads(message).get('scoreboardNumber', '1')))
        
    @app.route('/playerdb')
    def playerdb():
        return WebOps.get_playerdb()

    # The whole list, to the asker alone, whom _ws_guard has already let
    # through. A change is only told (`playerdb_changed`, WebServer.
    # on_playerdb_change): a page asks here when it needs the list.
    @ws_on('playerdb')
    def ws_playerdb(message):
        logger.debug("Emitting playerdb info.")
        WebServer.ws_emit('playerdb', WebOps.get_playerdb())
        # A handler that failed acks too (ws_on_error), with nothing: the
        # page tells the two apart by this.
        return {'ok': True}


    # Re-import the Top 8 from Start.gg (core since ADR-005 S3e-8, so it
    # works headless too). Answers "OK" whether the import started, one was
    # already running or no tournament is loaded -- as it always did.
    @app.route('/update-bracket')
    def update_bracket():
        WebOps.update_bracket()
        return "OK"

    @ws_on('update_bracket')
    def ws_update_bracket(message):
        WebOps.update_bracket()
        WebServer.ws_emit('update_bracket', "OK")

    # Load player from tag (core since ADR-005 S3e-4, so it works headless)
    @app.route('/scoreboard<scoreboardNumber>-load-player-from-tag-<team>-<player>')
    def load_player_from_tag(scoreboardNumber, team, player):
        if request.args.get('tag') is None:
            return "No tag provided"
        no_mains = request.args.get('no-mains') is not None
        return WebOps.load_player_from_tag(scoreboardNumber, html.unescape(request.args.get('tag')), team, player, no_mains)

    @ws_on('load_player_from_tag')
    def ws_load_player_from_tag(message):
        args = orjson.loads(message)
        if args.get('tag') is None:
            WebServer.ws_emit('load_player_from_tag', 'No tag provided')
            return
        no_mains = args.get('no-mains') is not None
        team = args.get('team')
        player = args.get('player')
        scoreboardNumber = args.get('scoreboardNumber', '1')
        WebServer.ws_emit('load_player_from_tag', WebOps.load_player_from_tag(
            scoreboardNumber, html.unescape(args.get('tag')), team, player, no_mains))

    @app.route('/load-commentator-from-tag-<caster>')
    def load_commentator_from_tag(caster):
        if request.args.get('tag') is None:
            return "No tag provided"
        no_mains = request.args.get('no-mains') is not None
        return WebOps.load_commentator_from_tag(caster, html.unescape(request.args.get('tag')), no_mains)

    @ws_on('load_commentator_from_tag')
    def ws_load_commentator_from_tag(message):
        args = orjson.loads(message)
        if args.get('tag') is None:
            WebServer.ws_emit('load_commentator_from_tag', 'No tag provided')
            return
        no_mains = args.get('no-mains') is not None
        caster = args.get('commentator')
        WebServer.ws_emit('load_commentator_from_tag', WebOps.load_commentator_from_tag(caster, html.unescape(args.get('tag')), no_mains))

    # Update bracket
    @app.route('/set-tournament')
    def set_tournament():
        return WebOps.load_tournament(request.args.get('url'))

    @ws_on('set_tournament')
    def ws_set_tournament(message):
        WebServer.ws_emit('set_tournament', WebOps.load_tournament(request.args.get('url')))

    @app.route('/states')
    def get_states():
        countryCode = request.args.get('countryCode', None)
        if not countryCode:
            abort(400, "countryCode not specified")

        result = WebOps.get_states(countryCode)
        if result is None and CountryCatalog.instance.IsLoaded():
            # A country the loaded catalog does not know: 400, rather than
            # Flask's 500 for a view that returned None. A known country
            # without regions is still its {}. Before the catalog is loaded
            # every code reads as unknown, so that is not a refusal (as
            # before; v1 answers NOT_READY there).
            raise WebOps.InvalidInput("countryCode is unknown")
        return result


    @ws_on('states')
    def ws_get_states(message):
        args = orjson.loads(message)
        return WebOps.get_states(args.get('countryCode', ''))
