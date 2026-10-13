import type { Requirement, RequirementKind, RequirementLink, RequirementRelation } from "../../types";

export const NODE_W = 210;
export const NODE_H = 30;
export const NODE_GAP_X = 12;
export const NODE_GAP_Y = 10;
export const CLUSTER_PAD = 14;
export const CLUSTER_HEAD = 32;
export const CLUSTER_GAP = 28;
export const MAX_ROW_WIDTH = 1500;
export const MAX_COLS = 3;
export const PAD = 24;
export const UNASSIGNED = "Unassigned";

export type RequirementNode = {
  id: number;
  requirement: Requirement;
  cluster: string;
  x: number;
  y: number;
  width: number;
  height: number;
};

export type RequirementCluster = {
  id: string;
  label: string;
  x: number;
  y: number;
  width: number;
  height: number;
  count: number;
};

export type RequirementEdge = {
  id: string;
  link: RequirementLink;
  from: RequirementNode;
  to: RequirementNode;
};

export type RequirementMapLayout = {
  nodes: RequirementNode[];
  clusters: RequirementCluster[];
  edges: RequirementEdge[];
  width: number;
  height: number;
  hidden: number;
};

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

export function clusterLabel(requirement: Requirement): string {
  return requirement.feature.trim() || UNASSIGNED;
}

export function buildRequirementMap({
  requirements,
  links,
  onlyLinked = false,
}: {
  requirements: Requirement[];
  links: RequirementLink[];
  onlyLinked?: boolean;
}): RequirementMapLayout {
  const ids = new Set(requirements.map((requirement) => requirement.id));
  const usable = links.filter((link) => ids.has(link.source_id) && ids.has(link.target_id));
  const linked = new Set(usable.flatMap((link) => [link.source_id, link.target_id]));
  const shown = onlyLinked ? requirements.filter((requirement) => linked.has(requirement.id)) : requirements;

  const groups = new Map<string, Requirement[]>();
  for (const requirement of shown) {
    const label = clusterLabel(requirement);
    groups.set(label, [...(groups.get(label) ?? []), requirement]);
  }
  const ordered = [...groups.entries()].sort(
    (a, b) => b[1].length - a[1].length || (a[0] === UNASSIGNED ? 1 : 0) - (b[0] === UNASSIGNED ? 1 : 0) || a[0].localeCompare(b[0])
  );

  const nodes: RequirementNode[] = [];
  const clusters: RequirementCluster[] = [];
  let x = PAD;
  let y = PAD;
  let rowHeight = 0;
  let width = 0;
  for (const [label, members] of ordered) {
    const cols = Math.min(MAX_COLS, Math.ceil(Math.sqrt(members.length)));
    const rows = Math.ceil(members.length / cols);
    const clusterWidth = CLUSTER_PAD * 2 + cols * NODE_W + (cols - 1) * NODE_GAP_X;
    const clusterHeight = CLUSTER_HEAD + CLUSTER_PAD * 2 + rows * NODE_H + (rows - 1) * NODE_GAP_Y;
    if (x > PAD && x + clusterWidth > MAX_ROW_WIDTH) {
      x = PAD;
      y += rowHeight + CLUSTER_GAP;
      rowHeight = 0;
    }
    clusters.push({ id: `cluster-${label}`, label, x, y, width: clusterWidth, height: clusterHeight, count: members.length });
    members.forEach((requirement, index) => {
      const col = index % cols;
      const row = Math.floor(index / cols);
      nodes.push({
        id: requirement.id,
        requirement,
        cluster: label,
        x: x + CLUSTER_PAD + col * (NODE_W + NODE_GAP_X),
        y: y + CLUSTER_HEAD + CLUSTER_PAD + row * (NODE_H + NODE_GAP_Y),
        width: NODE_W,
        height: NODE_H,
      });
    });
    width = Math.max(width, x + clusterWidth);
    rowHeight = Math.max(rowHeight, clusterHeight);
    x += clusterWidth + CLUSTER_GAP;
  }

  const byId = new Map(nodes.map((node) => [node.id, node]));
  const edges: RequirementEdge[] = usable
    .filter((link) => byId.has(link.source_id) && byId.has(link.target_id))
    .map((link) => ({ id: `edge-${link.id}`, link, from: byId.get(link.source_id)!, to: byId.get(link.target_id)! }));

  return {
    nodes,
    clusters,
    edges,
    width: width + PAD,
    height: (clusters.length ? y + rowHeight : PAD) + PAD,
    hidden: requirements.length - shown.length,
  };
}

export function edgePath(edge: RequirementEdge): string {
  const x1 = edge.from.x + edge.from.width / 2;
  const y1 = edge.from.y + edge.from.height / 2;
  const x2 = edge.to.x + edge.to.width / 2;
  const y2 = edge.to.y + edge.to.height / 2;
  const dx = x2 - x1;
  const dy = y2 - y1;
  const distance = Math.hypot(dx, dy) || 1;
  const bulge = Math.min(80, distance * 0.18);
  const cx = (x1 + x2) / 2 - (dy / distance) * bulge;
  const cy = (y1 + y2) / 2 + (dx / distance) * bulge;
  return `M ${x1} ${y1} Q ${cx} ${cy} ${x2} ${y2}`;
}

export const KIND_LABELS: Record<RequirementKind, string> = {
  functional: "Functional",
  non_functional: "Non-functional",
  business_rule: "Business rule",
  constraint: "Constraint",
  other: "Other",
};

export const KIND_ORDER: RequirementKind[] = ["functional", "non_functional", "business_rule", "constraint", "other"];

export type FeatureSummary = {
  label: string;
  total: number;
  counts: Record<RequirementKind, number>;
  conflicts: number;
  requirements: Requirement[];
};

export function summariseFeatures(requirements: Requirement[], links: RequirementLink[]): FeatureSummary[] {
  const conflicted = new Set(links.filter((link) => link.relation === "contradiction").flatMap((link) => [link.source_id, link.target_id]));
  const groups = new Map<string, Requirement[]>();
  for (const requirement of requirements) {
    const label = clusterLabel(requirement);
    groups.set(label, [...(groups.get(label) ?? []), requirement]);
  }
  return [...groups.entries()]
    .map(([label, members]) => ({
      label,
      total: members.length,
      counts: Object.fromEntries(KIND_ORDER.map((kind) => [kind, members.filter((member) => member.kind === kind).length])) as Record<RequirementKind, number>,
      conflicts: members.filter((member) => conflicted.has(member.id)).length,
      requirements: members,
    }))
    .sort((a, b) => (a.label === UNASSIGNED ? 1 : 0) - (b.label === UNASSIGNED ? 1 : 0) || b.total - a.total || a.label.localeCompare(b.label));
}

export function featureGaps(feature: FeatureSummary): string[] {
  if (feature.label === UNASSIGNED) return [];
  const gaps: string[] = [];
  if (feature.counts.functional > 0 && feature.counts.non_functional === 0) gaps.push("No non-functional requirement covers this feature.");
  if (feature.counts.non_functional > 0 && feature.counts.functional === 0) gaps.push("No functional requirement describes what this feature does.");
  return gaps;
}
