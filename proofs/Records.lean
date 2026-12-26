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
-- Otherwise both are ready, so a non-urgent switch needs a reason.
def trial (needs urgent explained sameBuild full sameSample allowed : Bool) : Bool :=
  allowed == ((if needs then sameBuild else (!urgent && explained)) && (!full || sameSample))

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

end Records
end Doctor
