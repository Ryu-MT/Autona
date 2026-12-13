import {useSelector} from "react-redux";
import {ReduxState} from "../redux/store";
import {TournamentLoad, readLoad} from "../EventPage/Cards";

// The tournament as the AppShell reads it (its header's name, its
// load-failure notice): the state's tournamentInfo name and load.

interface TournamentState {
    tournamentInfo?: {tournamentName?: unknown;
                      load?: Partial<TournamentLoad>};
}

export function useTournamentInfo(): {name: string; load: TournamentLoad} {
    const info = useSelector((root: ReduxState) =>
        (root.autonaState.autonaState as unknown as TournamentState)
            .tournamentInfo) ?? {};
    const name = typeof info.tournamentName === "string"
        ? info.tournamentName.trim() : "";
    return {name, load: readLoad(info.load)};
}
