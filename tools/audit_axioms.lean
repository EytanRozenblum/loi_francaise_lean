/-
Audit: which axioms do the theorems of the library depend on?

  lake env lean tools/audit_axioms.lean        (after `lake build`)

Walks every theorem whose name starts with `FrLaw` and collects the axioms it depends on,
directly or through any definition it mentions. Fails if there is any: the theorems are meant to
rest on no axiom at all, not even `propext`, `Quot.sound` or `Classical.choice`.

Left out: the lemmas Lean writes by itself for every structure (`*.injEq`, `*.inj`,
`*.sizeOf_spec`), which no proof here uses and which rest on `propext`. Declarations that are not
theorems and depend on axioms are listed apart: `idStr` and `numStr`, the helpers that turn
numbers back into text, borrow from Lean's library, and no theorem uses them.
-/
import Lean
import FrLaw
open Lean Elab Command

run_cmd do
  let env ← getEnv
  let names := env.constants.fold (init := #[]) fun acc n _ =>
    if (`FrLaw).isPrefixOf n then acc.push n else acc
  let mut axioms : NameSet := {}
  let mut theorems : Nat := 0
  let mut others : Array Name := #[]
  for n in names do
    let axs ← collectAxioms n
    if let some (.thmInfo _) := env.find? n then
      if let .str _ last := n then
        if last == "injEq" || last == "inj" || last == "sizeOf_spec" then continue
      theorems := theorems + 1
      if !axs.isEmpty then logInfo m!"{n} depends on {axs}"
      for a in axs do
        axioms := axioms.insert a
    else if !axs.isEmpty && !n.isInternal then
      others := others.push n
  logInfo m!"{theorems} theorems under `FrLaw` ({names.size} declarations in all); axioms the theorems depend on: {axioms.toList}"
  logInfo m!"declarations that are not theorems and do depend on axioms: {others.qsort Name.lt}"
  unless axioms.isEmpty do
    throwError "a theorem of the library depends on an axiom"
