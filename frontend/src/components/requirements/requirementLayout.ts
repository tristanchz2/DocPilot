import type { Requirement, RequirementKind, RequirementLink, RequirementRelation } from "../../types";

export const PAD = 32;
export const UNASSIGNED = "Unassigned";
export const COL_W = 276;
export const ROW_H = 30;
export const ROW_GAP = 6;
export const COL_HEAD = 46;
export const COL_PAD = 10;
export const GUTTER = 96;
export const ARC_RAIL = 26;
export const LANE_H = 12;

export type BoardColumn = {
  id: string;
  label: string;
  count: number;
  index: number;
  x: number;
  y: number;
  width: number;
  height: number;
};

export type RequirementNode = {
  id: number;
  requirement: Requirement;
  column: string;
  x: number;
  y: number;
  width: number;
  height: number;
};

export type RequirementEdge = {
  id: string;
  link: RequirementLink;
  from: RequirementNode;
  to: RequirementNode;
  route: "adjacent" | "over" | "within";
  path: string;
};

export type RequirementMapLayout = {
  columns: BoardColumn[];
  nodes: RequirementNode[];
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

export const KIND_LABELS: Record<RequirementKind, string> = {
  functional: "Functional",
  non_functional: "Non-functional",
  business_rule: "Business rule",
  constraint: "Constraint",
  other: "Other",
};

export const KIND_ORDER: RequirementKind[] = ["functional", "non_functional", "business_rule", "constraint", "other"];

export function clusterLabel(requirement: Requirement): string {
  return requirement.feature.trim() || UNASSIGNED;
}

function groupByFeature(requirements: Requirement[]): [string, Requirement[]][] {
  const groups = new Map<string, Requirement[]>();
  for (const requirement of requirements) {
    const label = clusterLabel(requirement);
    groups.set(label, [...(groups.get(label) ?? []), requirement]);
  }
  return [...groups.entries()].sort(
    (a, b) => (a[0] === UNASSIGNED ? 1 : 0) - (b[0] === UNASSIGNED ? 1 : 0) || b[1].length - a[1].length || a[0].localeCompare(b[0])
  );
}

export function orderColumns(groups: [string, Requirement[]][], links: RequirementLink[]): string[] {
  const feature = new Map<number, string>();
  for (const [label, members] of groups) for (const member of members) feature.set(member.id, label);
  const between = new Map<string, number>();
  const total = new Map<string, number>();
  for (const link of links) {
    const a = feature.get(link.source_id);
    const b = feature.get(link.target_id);
    if (!a || !b || a === b) continue;
    const key = [a, b].sort().join("\u0000");
    between.set(key, (between.get(key) ?? 0) + 1);
    total.set(a, (total.get(a) ?? 0) + 1);
    total.set(b, (total.get(b) ?? 0) + 1);
  }
  const size = new Map(groups.map(([label, members]) => [label, members.length]));
  const rank = (label: string) => [total.get(label) ?? 0, size.get(label) ?? 0, label === UNASSIGNED ? 0 : 1] as const;
  const better = (a: string, b: string) => {
    const ra = rank(a);
    const rb = rank(b);
    return ra[0] - rb[0] || ra[1] - rb[1] || ra[2] - rb[2] || b.localeCompare(a);
  };
  const remaining = new Set(groups.map(([label]) => label));
  const order: string[] = [];
  let current = [...remaining].sort((a, b) => better(b, a))[0];
  while (current) {
    order.push(current);
    remaining.delete(current);
    const last = current;
    current = [...remaining].sort((a, b) => {
      const wa = between.get([last, a].sort().join("\u0000")) ?? 0;
      const wb = between.get([last, b].sort().join("\u0000")) ?? 0;
      return wb - wa || better(b, a);
    })[0];
  }
  return order;
}

function round(value: number): number {
  return Math.round(value * 100) / 100;
}

function centreY(node: RequirementNode): number {
  return node.y + node.height / 2;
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
  const groups = groupByFeature(shown);
  const hidden = requirements.length - shown.length;
  if (!groups.length) return { columns: [], nodes: [], edges: [], width: PAD * 2, height: PAD * 2, hidden };

  const byLabel = new Map(groups);
  const order = orderColumns(groups, usable);
  const columnIndex = new Map(order.map((label, index) => [label, index]));
  const featureOf = new Map<number, string>();
  for (const [label, members] of groups) for (const member of members) featureOf.set(member.id, label);

  const over = usable
    .map((link) => [columnIndex.get(featureOf.get(link.source_id)!)!, columnIndex.get(featureOf.get(link.target_id)!)!, link] as const)
    .filter(([a, b]) => Math.abs(a - b) > 1)
    .map(([a, b, link]) => ({ link, left: Math.min(a, b), right: Math.max(a, b) }))
    .sort((a, b) => b.right - b.left - (a.right - a.left) || a.left - b.left);
  const lanes: { left: number; right: number }[][] = [];
  const laneOf = new Map<number, number>();
  for (const entry of over) {
    let lane = lanes.findIndex((taken) => taken.every((span) => entry.right <= span.left || entry.left >= span.right));
    if (lane === -1) {
      lanes.push([]);
      lane = lanes.length - 1;
    }
    lanes[lane].push({ left: entry.left, right: entry.right });
    laneOf.set(entry.link.id, lane);
  }
  const topRail = lanes.length ? 18 + lanes.length * LANE_H : 0;
  const top = PAD + topRail;

  const columns: BoardColumn[] = order.map((label, index) => {
    const count = byLabel.get(label)!.length;
    return {
      id: `column-${label}`,
      label,
      count,
      index,
      x: PAD + index * (COL_W + GUTTER),
      y: top,
      width: COL_W,
      height: COL_HEAD + COL_PAD * 2 + count * ROW_H + (count - 1) * ROW_GAP,
    };
  });
  const nodes: RequirementNode[] = [];
  for (const column of columns) {
    byLabel.get(column.label)!.forEach((requirement, row) => {
      nodes.push({
        id: requirement.id,
        requirement,
        column: column.label,
        x: column.x + ARC_RAIL,
        y: column.y + COL_HEAD + COL_PAD + row * (ROW_H + ROW_GAP),
        width: COL_W - ARC_RAIL - COL_PAD,
        height: ROW_H,
      });
    });
  }
  const byId = new Map(nodes.map((node) => [node.id, node]));
  const edges: RequirementEdge[] = usable.map((link) => {
    let from = byId.get(link.source_id)!;
    let to = byId.get(link.target_id)!;
    const fromColumn = columnIndex.get(from.column)!;
    const toColumn = columnIndex.get(to.column)!;
    if (fromColumn > toColumn || (fromColumn === toColumn && from.y > to.y)) [from, to] = [to, from];
    const ay = centreY(from);
    const by = centreY(to);
    if (from.column === to.column) {
      const x = from.x;
      const bulge = 14 + Math.min(10, (by - ay) / 60);
      return { id: `edge-${link.id}`, link, from, to, route: "within", path: `M ${x} ${round(ay)} C ${round(x - bulge)} ${round(ay)} ${round(x - bulge)} ${round(by)} ${x} ${round(by)}` };
    }
    const ax = from.x + from.width;
    const bx = to.x;
    if (Math.abs(fromColumn - toColumn) === 1) {
      return { id: `edge-${link.id}`, link, from, to, route: "adjacent", path: `M ${ax} ${round(ay)} C ${round(ax + GUTTER / 2)} ${round(ay)} ${round(bx - GUTTER / 2)} ${round(by)} ${bx} ${round(by)}` };
    }
    const lane = laneOf.get(link.id) ?? 0;
    const rise = ax + 34 + lane * 7;
    const drop = bx - 34 - lane * 7;
    const rail = PAD + 10 + (lanes.length - 1 - lane) * LANE_H;
    const path = [
      `M ${ax} ${round(ay)}`,
      `L ${round(rise - 10)} ${round(ay)}`,
      `Q ${rise} ${round(ay)} ${rise} ${round(ay - 10)}`,
      `L ${rise} ${round(rail + 10)}`,
      `Q ${rise} ${rail} ${round(rise + 10)} ${rail}`,
      `L ${round(drop - 10)} ${rail}`,
      `Q ${drop} ${rail} ${drop} ${round(rail + 10)}`,
      `L ${drop} ${round(by - 10)}`,
      `Q ${drop} ${round(by)} ${round(drop + 10)} ${round(by)}`,
      `L ${bx} ${round(by)}`,
    ].join(" ");
    return { id: `edge-${link.id}`, link, from, to, route: "over", path };
  });

  return {
    columns,
    nodes,
    edges,
    width: PAD * 2 + columns.length * COL_W + (columns.length - 1) * GUTTER,
    height: top + Math.max(...columns.map((column) => column.height)) + PAD,
    hidden,
  };
}

export type FeatureSummary = {
  label: string;
  total: number;
  counts: Record<RequirementKind, number>;
  conflicts: number;
  requirements: Requirement[];
};

export function summariseFeatures(requirements: Requirement[], links: RequirementLink[]): FeatureSummary[] {
  const conflicted = new Set(links.filter((link) => link.relation === "contradiction" && !link.resolution).flatMap((link) => [link.source_id, link.target_id]));
  return groupByFeature(requirements).map(([label, members]) => ({
    label,
    total: members.length,
    counts: Object.fromEntries(KIND_ORDER.map((kind) => [kind, members.filter((member) => member.kind === kind).length])) as Record<RequirementKind, number>,
    conflicts: members.filter((member) => conflicted.has(member.id)).length,
    requirements: members,
  }));
}

export function featureGaps(feature: FeatureSummary): string[] {
  if (feature.label === UNASSIGNED) return [];
  const gaps: string[] = [];
  if (feature.counts.functional > 0 && feature.counts.non_functional === 0) gaps.push("No non-functional requirement covers this feature.");
  if (feature.counts.non_functional > 0 && feature.counts.functional === 0) gaps.push("No functional requirement describes what this feature does.");
  return gaps;
}
