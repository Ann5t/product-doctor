/- Independent contract for a single release at a fixed build. Check both accepted
   and rejected commands, including the public answers after reopening the job. -/
namespace Doctor
namespace Graph

inductive Mark where
  | fresh | sent | unknown | due | stalled | checking | passed | known
  deriving DecidableEq
inductive Place where
  | live | blocked | withdrawn | stranded | suspended
  deriving DecidableEq
inductive Input where
  | submit | repeatOp | verify | done | absent | report | noNews | sample | accept
  | offline | restore | reinstate | cancel | close | hold | resume | idea | select | unlink | adopt
  deriving DecidableEq

structure Node where
  mark : Mark
  place : Place
  paused : Bool
  reviewed : Bool
  deriving DecidableEq

structure View where
  action : Action
  selected : Bool
  remaining : Bool
  blocked : Bool
  confirm : Bool
  verify : Bool
  deriving DecidableEq

structure Edge where
  event : Input
  committed : Bool
  target : Node
  view : View

def commands : List Input :=
  [.submit, .repeatOp, .verify, .done, .absent, .report, .noNews, .sample, .accept,
   .offline, .restore, .reinstate, .cancel, .close, .hold, .resume, .idea, .select, .unlink, .adopt]

-- Independent description of reachable combinations at a single version.
def inScope (s : Node) : Bool :=
  if s.place == .live then !s.reviewed || s.mark == .passed
  else if s.place == .stranded then s.mark == .unknown
  else if s.place == .suspended then s.mark == .fresh || s.mark == .known || s.mark == .due
  else if s.place == .withdrawn && s.mark == .unknown then !s.reviewed
  else s.mark == .fresh || s.mark == .known || s.mark == .unknown || s.mark == .due

theorem commandCoverage (i : Input) : commands.contains i = true := by
  cases i <;> rfl

def visible (s : Node) : View :=
  let m := s.mark
  let waiting := m == .sent || m == .checking || m == .unknown
  let receipt := s.place == .withdrawn && m == .unknown
  let active := receipt || (s.place == .live && m != .passed)
  let left := receipt || (s.place != .withdrawn && s.place != .suspended && m != .passed)
  let selected := !s.paused && active
  let action : Action :=
    if s.paused then .pause
    else if active then (if waiting then .inspect else if m == .stalled then .change else .work)
    else if !s.reviewed then .review
    else if left then .blocked else .deliver
  ⟨action, selected, left, s.place == .blocked || s.place == .stranded, selected && m == .unknown,
   selected && (m == .due || m == .checking || m == .stalled)⟩

def parked : Mark → Mark
  | .sent => .unknown
  | .passed => .known
  | .checking | .stalled => .due
  | .fresh => .fresh
  | .known => .known
  | .due => .due
  | .unknown => .unknown

def follow (s : Node) (i : Input) : Option Node :=
  if s.paused then
    if i == .resume then some {s with paused := false} else none
  else
    let m := s.mark
    let view := visible s
    let change := fun (toMark : Mark) (place : Place) => some (Node.mk toMark place false false)
    let live := fun (toMark : Mark) => if s.place == .live then change toMark .live else none
    match i with
    | .hold => some {s with paused := true}
    | .submit | .repeatOp => if m == .fresh then live .sent else none
    | .verify => if m == .due || m == .known || m == .stalled then live .checking else none
    | .done | .absent =>
      if view.selected && (m == .unknown || m == .sent) then
        change (if i == .done then .due else .fresh) s.place
      else none
    | .accept => if m == .checking || m == .sent then live .passed else none
    | .report | .noNews =>
      if m == .checking then live (if i == .report then .due else .stalled) else none
    | .offline =>
      if !view.remaining then none
      else if s.place == .withdrawn || s.place == .stranded then change .unknown .stranded
      else change (parked m) .blocked
    | .cancel =>
      let offline := s.place == .stranded || (s.place == .blocked && m == .unknown)
      let held := s.place == .suspended || s.place == .blocked
      change (parked m) (if offline then .stranded else if held then .suspended else .withdrawn)
    | .restore =>
      if s.place == .stranded then change .unknown .withdrawn
      else if m == .passed || s.place == .blocked then change (parked m) .live
      else none
    | .reinstate =>
      if s.place == .suspended then change (parked m) .blocked
      else if s.place == .withdrawn && m != .unknown then change (parked m) .live else none
    | .close => if view.action == .review then some {s with reviewed := true} else none
    | .idea => if view.action == .inspect then none else some s
    | .select =>
      if view.action != .inspect && view.remaining && s.place != .stranded then change m s.place else none
    | .sample => if m == .checking then live .due else none
    | .resume | .unlink | .adopt => none

def matchesEdge (s : Node) (e : Edge) : Bool :=
  let expected := follow s e.event
  let target := expected.getD s
  e.committed == expected.isSome && e.target == target && e.view == visible target

def check (s : Node) (v : View) (es : List Edge) : Bool :=
  v == visible s && es.map Edge.event == commands && es.all (matchesEdge s)

-- A successful response, an explicit user resume and restoration of a blocked
-- service are inputs from the environment. Cancellation is never an escape.
def distance (s : Node) : Nat :=
  if s.paused then 10
  else if s.place == .blocked || s.place == .stranded then (if s.reviewed then 8 else 9)
  else if (visible s).action == .deliver then 0
  else if (visible s).action == .review then 1
  else match s.mark with
    | .checking => 2
    | .known | .stalled | .due => 3
    | .sent => 4
    | .fresh => 5
    | .unknown => 6
    | .passed => 1

def forward (s : Node) (i : Input) : Bool :=
  match follow s i with
  | none => false
  | some t => inScope t && decide (distance t < distance s)

-- The choice comes from the public summary for each actual witness.
def progresses (s : Node) (choice : Option Input) : Bool :=
  match choice with
  | none => (visible s).action == .deliver
  | some i =>
    let allowed := match (visible s).action with
      | .pause => i == .resume
      | .blocked => i == .restore
      | .review => i == .close
      | .work | .change => i == .submit || i == .verify
      | .inspect => i == .accept || i == .done
      | .deliver => false
    allowed && forward s i && (s.mark != .unknown || i != .done || forward s .absent)

-- Independent conclusion: cancellation, disconnection and pause never imply delivery.
theorem noUnresolvedDelivery (m : Mark) (p : Place) (a r : Bool)
    (u : (m == .unknown || m == .sent) = true) (v : inScope ⟨m,p,a,r⟩ = true) :
    ((visible ⟨m,p,a,r⟩).action == .deliver) = false := by
  cases m <;> first | contradiction | cases p <;> cases a <;> cases r <;> first | contradiction | rfl

def waiting (s : Node) := s.mark == .unknown || s.mark == .sent
def noReceipt (i : Input) := i != .done && i != .absent && i != .accept
def advance (s : Node) (op : Input) := (follow s op).getD s

theorem waitOne (s : Node) (i : Input)
    (h : waiting s = true) (u : noReceipt i = true) : waiting (advance s i) = true := by
  rcases s with ⟨m, p, a, r⟩
  cases m <;> first | contradiction |
    cases p <;> cases a <;> cases i <;> first | contradiction | rfl | cases r <;> rfl

private theorem splitAnd {a b : Bool} (h : (a && b) = true) : a = true ∧ b = true := by
  cases a <;> cases b <;> first | contradiction | exact ⟨rfl, rfl⟩

theorem noRepeatUntilReceipt (steps : List Input) (s : Node)
    (h : waiting s = true) (u : steps.all noReceipt = true) :
    follow (steps.foldl advance s) .repeatOp = none ∧
    follow (steps.foldl advance s) .submit = none := by
  induction steps generalizing s with
  | nil =>
    rcases s with ⟨m, p, a, r⟩
    cases m <;> first | contradiction | cases a <;> exact ⟨rfl,rfl⟩
  | cons head tail ih =>
    have pair := splitAnd (List.all_cons.symm.trans u)
    exact ih (advance s head) (waitOne s head h pair.left) pair.right

end Graph

#print axioms Graph.commandCoverage
#print axioms Graph.noRepeatUntilReceipt
#print axioms Graph.noUnresolvedDelivery
end Doctor
