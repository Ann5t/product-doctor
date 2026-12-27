/- Compiled after Policy.lean. Infer the facts from the same small records the
   production entry points receive, never from their precomputed ready lists. -/
namespace Doctor
namespace Records

inductive Step where
  | todo | stalled | passed | blocked | withdrawn | idea
  deriving DecidableEq
inductive Link where
  | free | after | needs
  deriving DecidableEq
inductive Pick where
  | none | left | right
  deriving DecidableEq

def outstanding (s : Step) : Bool :=
  s == .todo || s == .stalled || s == .blocked

def available (s : Step) : Bool := s == .todo || s == .stalled

-- The second task may depend on the first. An urgent first task never yields.
def view (a b : Step) (link : Link) (urgent paused pending reviewed : Bool)
    (answer : Action) (selected : Pick) (complete remA remB blockedA blockedB : Bool) : Bool :=
  let left := available a
  let right := available b && match link with
    | .free => true
    | .after => !outstanding a
    | .needs => a == .passed
  let pick : Pick :=
    if pending then .left
    else if right && (!left || (!urgent && a == .stalled && b == .todo)) then .right
    else if left then .left else .none
  let stalled := (pick == .left && a == .stalled) || (pick == .right && b == .stalled)
  chooseLaw paused pending (left || right) stalled reviewed (outstanding a || outstanding b) answer &&
    selected == (if paused then .none else pick) && complete == (answer == .deliver) &&
    remA == outstanding a && remB == outstanding b &&
    blockedA == (a == .blocked) &&
    blockedB == (b == .blocked || (outstanding b && link == .needs && a == .withdrawn))

-- Attempt the second task. With a dependency the first has already passed.
-- Advisory urgency and the phrasing of a reason cannot remove an available choice.
def trial (needs _urgent _explained sameBuild full sameSample allowed : Bool) : Bool :=
  allowed == ((!needs || sameBuild) && (!full || sameSample))

inductive Local where
  | omitted | offline | installed
  deriving DecidableEq
inductive Who where
  | missing | release | device
  deriving DecidableEq
inductive Result where
  | reject | blocked | deliver
  deriving DecidableEq

-- Derive the required assignment from the two original commitments, not the audit.
def closing (localState : Local) (reread : Bool) (first second : Who)
    (offline sameVersion extra : Bool) (result : Result) : Bool :=
  result == (if !reread || first != .release || second != .device || extra then .reject
    else if localState == .installed && !offline && sameVersion then .deliver
    else if localState == .offline && offline && !sameVersion then .blocked
    else .reject)

inductive Extra where
  | none | plain | file | result
inductive Scope where
  | auto | only | apart
  deriving DecidableEq

-- Optional ideas cannot change the need to reassess an accepted result.
def impact (output : Bool) (_ : Extra) (scope : Scope) (allowed reopen links : Bool) : Bool :=
  allowed == (output || scope != .auto) && reopen == (allowed && scope != .apart) && links

-- Binding at intake and binding an addition have the very same obligation.
def parts (_late covered inspected completed : Bool) : Bool :=
  completed == (covered && inspected)

-- Neither disconnection nor the cause of an update can let the old version
-- complete the new job. The next release must also be possible.
def versions (_loss _done _bug ready newVersion review : Bool) : Bool :=
  ready && newVersion && review

inductive Route where
  | pending | accepted | early | late | missing | missingLate
  deriving DecidableEq

inductive Receipt where
  | unknown | done | absent
  deriving DecidableEq

-- A new submission supersedes the last response, never earlier confirmed builds.
def reports (prior changed : Bool) (route : Route) (pending : Bool)
    (last : Receipt) (current r1 r2 : Bool) : Bool :=
  let expected := match route with
    | .pending => Receipt.unknown
    | .missing | .missingLate => .absent
    | .accepted | .early | .late => .done
  pending == (route == .pending) && last == expected && current &&
    r1 == (prior || (!changed && expected == .done)) && r2 == (changed && expected == .done)

-- Expected user outcomes, independent of the rule that selected the action.
def promotions (stamped _loss advised substitute needsNew finished : Bool) : Bool :=
  advised && !substitute && (needsNew != stamped) && finished

def batches (changed _late _loss premature owed sampled needsNew finished : Bool) : Bool :=
  !premature && owed && sampled && (needsNew == changed) && finished

def instructions (pending _repeat _pause stale withdrawn confirm finished : Bool) : Bool :=
  !stale && withdrawn && (pending == confirm) && finished

def knownResults (_read _restart _file duplicate reused finished : Bool) : Bool :=
  !duplicate && !reused && finished

def knownPrerequisites (_declared _refused _linked _restart retained retry changed duplicate closed : Bool) : Bool :=
  retained && !retry && !changed && !duplicate && closed

def handoffs (missing attached _init add submitted kept remote required discarded finished : Bool) : Bool :=
  (add == missing) && (submitted != missing) && kept && remote &&
    (attached == required) && !discarded && finished

def parallelReceipts (_active _done _repeat wrong paused accepted correct sameBuild kept finished : Bool) : Bool :=
  !wrong && !paused && accepted && correct && sameBuild && kept && finished

def revivals (parallel _earlier _restored _done work exclusive blocked inspectReceipt finished : Bool) : Bool :=
  (parallel == work) && exclusive && blocked && inspectReceipt && finished

def replacements (_read _full _early premature reused samePart finished : Bool) : Bool :=
  !premature && !reused && samePart && finished

def samplePurpose (sampled verified reset ready accepted finished : Bool) : Bool :=
  let allowed := sampled && verified && !reset
  (ready == allowed) && (accepted == allowed) && finished

def refusals (parallel _pause _outage _firstLoss _secondLoss _full wrongBuild retry switched change repeated blocked finished : Bool) : Bool :=
  !wrongBuild && retry && (parallel == switched) && change && !repeated && blocked && finished

def alignments (_peer _order _flip reopens guided finished : Bool) : Bool :=
  reopens && guided && finished

def groupChanges (_linked _done _full reused assigned stale finished : Bool) : Bool :=
  !reused && assigned && !stale && finished

def copyHistory (separate merge explained _left _right closed : Bool) : Bool :=
  closed == (!separate || !merge || explained)

def repeatedTerms (_cancel _first _repeat stale borrowed ambiguous bound missed finished : Bool) : Bool :=
  !stale && !borrowed && !ambiguous && bound && !missed && finished

def changeWindow (_inflight _full _pause during later old14 old15 separate finished : Bool) : Bool :=
  !during && !later && !old14 && !old15 && separate && finished

def manifests (_remote _change _outage _extra _newBuild lost duplicate moved finished : Bool) : Bool :=
  !lost && !duplicate && moved && finished

def occurrences (_full _reverse _late _enumeration stale detached borrowed mapped closed : Bool) : Bool :=
  !stale && !detached && !borrowed && mapped && closed

def intake (named _sameName _remote _introduced hinted short substitute closed : Bool) : Bool :=
  hinted && !short && (substitute != named) && closed

def correspondence (moved swapped newVersion sameName _named accepted closed : Bool) : Bool :=
  (accepted == (newVersion || !swapped || (moved && sameName))) && closed

def messages (_repeated _later _read _reverse guided stale changed closed : Bool) : Bool :=
  guided && !stale && changed && closed

def witnesses (_named _upgrade _remote extra swapped ready closed : Bool) : Bool :=
  !swapped && (ready != extra) && closed

def propagation (_identical _indirect _remote _mixed short wrong matched closed : Bool) : Bool :=
  !short && !wrong && matched && closed

def pairedDeliveries (_early _reverse _extra same _moved closed explained : Bool) : Bool :=
  (closed != same) && explained

def chronology (_remote stopped _other later stale noted sent closed : Bool) : Bool :=
  !stale && noted && (sent == (stopped == later)) && closed

def upgradeDecisions (_pause _boundary _later repeated remaining stale fresh : Bool) : Bool :=
  !repeated && remaining && !stale && fresh

def firstFiles (promised duplicate _first _switch two ready closed : Bool) : Bool :=
  (two == (promised || duplicate)) && (ready != two) && closed

def boundaries (punctuation _pair _append _gap hints changed closed : Bool) : Bool :=
  (hints == punctuation) && !changed && closed

def sources (_full _stop _newline _context ok changed closed : Bool) : Bool :=
  ok && !changed && closed

def distribution (renamed changed shared extra accepted after : Bool) : Bool :=
  (accepted == !(shared || (renamed && changed && extra))) && after

def gaps (_early _delta _prefix _suffix changed kept closed : Bool) : Bool :=
  !changed && kept && closed

def routes (_withdraw _indirect _ordered _appointed inherited picked jumped resumed : Bool) : Bool :=
  inherited && picked && jumped && resumed

def newOrders (_later _group _closed _output early stale kept passed : Bool) : Bool :=
  !early && !stale && kept && passed

def filings (_split _reverse _other _paused duplicate accepted preserved closed : Bool) : Bool :=
  !duplicate && accepted && preserved && closed

def derivative (_bug _group _closed _output revoked wrong accepted verified : Bool) : Bool :=
  !wrong && (accepted != revoked) && verified

def targets (_complete separate _initial _implicit started closed : Bool) : Bool :=
  (started == separate) && (closed == separate)

def jointOrders (_first _block _add started _reverse accepted stopped : Bool) : Bool :=
  (accepted != started) && (stopped != started)

def variantSets (_redundant _split _reverse distinct bilingual accepted closed : Bool) : Bool :=
  (accepted == (!distinct || bilingual)) && closed

def renewed (_restore _split _pause _remote old changed closed : Bool) : Bool :=
  !old && changed && closed

def scopeBindings (_gap _group _rename _full admitted closed : Bool) : Bool :=
  !admitted && closed

def regenerations (sent _paused _moved _prior recreated resent localCopy closed : Bool) : Bool :=
  (recreated != sent) && !resent && (localCopy != sent) && closed

def delayedChanges (_interleave _done _gap _paused accepted closed : Bool) : Bool :=
  accepted && closed

def coherent (_full joined _swapped _alias admitted closed : Bool) : Bool :=
  (admitted != joined) && closed

def reaffirmed (_remote _extended _revived _closed fragment created complete : Bool) : Bool :=
  !fragment && created && complete

def predecessors (_paired pending _renamed _paused initial closed : Bool) : Bool :=
  (initial != pending) && closed

def additionalCopies (_named _renamed _extra _reverse duplicate reused closed : Bool) : Bool :=
  !duplicate && !reused && closed

def mixedOrders (_file _group _first _reverse partialOnly accepted closed : Bool) : Bool :=
  !partialOnly && accepted && closed

def sameRecipients (_reverse _external _finished _paused invalid accepted closed : Bool) : Bool :=
  !invalid && accepted && closed

def manyPlaces (_double _reverse _moved _extra complete accepted restored : Bool) : Bool :=
  (complete == accepted) && restored

def repairNames (sent _nested _similar _paused newBuild offered allowed closed : Bool) : Bool :=
  (offered == (!sent || newBuild)) && (allowed == offered) && closed

def otherFiles (_named _partial _shared _reverse reused dropped done : Bool) : Bool :=
  !reused && !dropped && done

def initialPlaces (_named blocked _extra _reverse accepted explained : Bool) : Bool :=
  (accepted != blocked) && explained

-- Both recipients need their own copy even when one consumes the other as input.
-- A separate approval can excuse sharing with c, never a missing destination for b.
def sourceDeliveries (derived reuse separate _reverse promised accepted explained restored : Bool) : Bool :=
  (accepted == (separate && (derived || !reuse || !promised))) &&
    (explained == separate) && restored

def distinctVerbs (_full _second _west _reverse inferred closed : Bool) : Bool :=
  !inferred && closed

def addedTerms (_extended _closed _blocked _paused early verified : Bool) : Bool :=
  !early && verified

def historicalFiles (wrong _renamed _paused same accepted ready closed : Bool) : Bool :=
  (accepted == (!wrong || same)) && ready && closed

def sharedDirectives (_restore _reverse _separate _extra atomic bound denied missed closed : Bool) : Bool :=
  atomic && bound && denied && !missed && closed

end Records
end Doctor
