from pbpstats.data_loader.live.enhanced_pbp.loader import LiveEnhancedPbpLoader
from unittest.mock import patch


def align(loader):
    for e in loader.items:
        if (
            e.action_type == "rebound"
            and e.sub_type == "defensive"
            and e.previous_event
        ):
            e.offense_team_id = e.previous_event.offense_team_id


from pbpstats.resources.enhanced_pbp.live.enhanced_pbp_item import LiveEnhancedPbpItem
from pbpstats.data_loader import LivePossessionFileLoader, LivePossessionLoader


@patch.object(LiveEnhancedPbpLoader, "_change_team_id_on_drebs", align)
def parse(root, gid):
    source = LivePossessionFileLoader(str(root))
    load = source.enhanced_pbp_source_loader.load_data

    def corrected(gid):
        data = load(gid)
        if data["game"]["gameId"] != gid:
            raise ValueError("wrong game")
        for a in data["game"]["actions"]:
            # DAL double exit for Washington. Sasser has exactly 122 excess seconds.
            if (
                gid == "0022600142"
                and a["period"] == 3
                and a["clock"] == "PT02M02.00S"
                and a.get("personId") == 1629023
                and a["actionType"] == "substitution"
                and a["subType"] == "out"
            ):
                a["personId"] = 1631204
        return data

    source.enhanced_pbp_source_loader.load_data = corrected
    with (
        patch.object(LiveEnhancedPbpItem, "player1_id", 0, create=True),
        patch.object(LiveEnhancedPbpItem, "team_id", 0, create=True),
    ):
        game = LivePossessionLoader(gid, source)
        for e in game.events:
            e.player1_id = e.player1_id
            e.team_id = e.team_id
        return game
