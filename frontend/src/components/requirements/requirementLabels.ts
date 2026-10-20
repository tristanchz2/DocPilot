import type { RequirementKind, RequirementRelation } from "../../types";

export const RELATION_VERBS: Record<RequirementRelation, string> = {
  contradiction: "contradicts",
  duplicate: "duplicates",
  refinement: "refines",
};

export const RELATION_LABELS: Record<RequirementRelation, string> = {
  contradiction: "Contradictions",
  duplicate: "Duplicates",
  refinement: "Refinements",
};

export const RELATION_ORDER: RequirementRelation[] = ["contradiction", "duplicate", "refinement"];

export const KIND_LABELS: Record<RequirementKind, string> = {
  functional: "Functional",
  non_functional: "Non-functional",
  business_rule: "Business rule",
  constraint: "Constraint",
  other: "Other",
};

export const KIND_ORDER: RequirementKind[] = ["functional", "non_functional", "business_rule", "constraint", "other"];
