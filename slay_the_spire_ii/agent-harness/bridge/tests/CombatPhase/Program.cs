using System.Reflection;
using System.Reflection.Metadata;
using System.Reflection.PortableExecutable;
using MegaCrit.Sts2.Core.Combat;
using MegaCrit.Sts2.Core.Entities.Multiplayer;
using MegaCrit.Sts2.Core.Entities.Players;
using MegaCrit.Sts2.Core.GameActions.Multiplayer;
using MegaCrit.Sts2.Core.Runs;

if (args.Length != 1)
    throw new ArgumentException("Pass the path to the bundled STS2_Bridge.dll.");

string path = Path.GetFullPath(args[0]);
using (var pe = new PEReader(File.OpenRead(path)))
{
    var metadata = pe.GetMetadataReader();
    if (metadata.MemberReferences.Any(handle =>
        metadata.GetString(metadata.GetMemberReference(handle).Name) == "get_IsPlayPhase"))
        throw new InvalidOperationException("The bundle still references the removed combat getter.");
}

var method = Assembly.LoadFrom(path).GetType("STS2_Bridge.CombatPhase", throwOnError: true)!
    .GetMethod("IsPlayableFor", BindingFlags.Static | BindingFlags.NonPublic)!;
var playable = method.CreateDelegate<Func<Player?, bool>>();
var me = new Player();
var other = new Player();
var queue = RunManager.Instance.ActionQueueSynchronizer;

void Check(ActionSynchronizerCombatState phase, Player? player, bool expected)
{
    queue.CombatState = phase;
    if (playable(player) != expected)
        throw new InvalidOperationException($"Unexpected play permission during {phase}, expected {expected}.");
}

Check(ActionSynchronizerCombatState.NotInCombat, me, false);
Check(ActionSynchronizerCombatState.PreCombatSetup, me, false);
Check(ActionSynchronizerCombatState.PlayPhase, me, true);
Check(ActionSynchronizerCombatState.PlayPhase, null, false);
Check(ActionSynchronizerCombatState.EndTurnPhaseOne, me, false);
Check(ActionSynchronizerCombatState.NotPlayPhase, me, false);
CombatManager.Instance.PlayersTakingExtraTurn = [other];
Check(ActionSynchronizerCombatState.PlayPhase, me, false);
Check(ActionSynchronizerCombatState.PlayPhase, other, true);
Console.WriteLine("Bundled bridge passed all eight combat-phase checks.");

// Match the 0.111 enum layout, which differs from the 0.107 build reference.
namespace MegaCrit.Sts2.Core.Entities.Multiplayer
{
    public enum ActionSynchronizerCombatState { NotInCombat, PreCombatSetup, PlayPhase, EndTurnPhaseOne, NotPlayPhase }
}
namespace MegaCrit.Sts2.Core.Entities.Players
{
    public sealed class Player { }
}
namespace MegaCrit.Sts2.Core.Combat
{
    public sealed class CombatManager
    {
        public static CombatManager Instance { get; } = new();
        public IReadOnlyList<Player> PlayersTakingExtraTurn { get; set; } = [];
    }
}
namespace MegaCrit.Sts2.Core.GameActions.Multiplayer
{
    public sealed class ActionQueueSynchronizer
    {
        public ActionSynchronizerCombatState CombatState { get; set; }
    }
}
namespace MegaCrit.Sts2.Core.Runs
{
    public sealed class RunManager
    {
        public static RunManager Instance { get; } = new();
        public ActionQueueSynchronizer ActionQueueSynchronizer { get; } = new();
    }
}
