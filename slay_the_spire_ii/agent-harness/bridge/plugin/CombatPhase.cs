using System;
using System.Linq;
using MegaCrit.Sts2.Core.Combat;
using MegaCrit.Sts2.Core.Entities.Multiplayer;
using MegaCrit.Sts2.Core.Entities.Players;
using MegaCrit.Sts2.Core.Runs;

namespace STS2_Bridge;

internal static class CombatPhase
{
    internal static bool IsPlayableFor(Player? player)
    {
        var phase = RunManager.Instance.ActionQueueSynchronizer.CombatState;
        // The game inserted PreCombatSetup before PlayPhase in 0.111, changing its numeric value.
        if (player == null || Enum.GetName(phase) != nameof(ActionSynchronizerCombatState.PlayPhase))
            return false;

        var extraTurnPlayers = CombatManager.Instance.PlayersTakingExtraTurn;
        return extraTurnPlayers.Count == 0 || extraTurnPlayers.Contains(player);
    }
}
