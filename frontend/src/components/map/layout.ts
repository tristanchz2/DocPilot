import type { Concept, ConceptProgress, ConceptTopic, DocumentResponse } from "../../types";

export type MasteryBand = "unpractised" | "low" | "mid" | "high";
export type MapMode = "topic" | "file";

export const MASTERY_BANDS: { band: MasteryBand; label: string; hint: string }[] = [
  { band: "unpractised", label: "Not practised", hint: "No answers yet" },
  { band: "low", label: "Needs work", hint: "Under half of recent answers right" },
  { band: "mid", label: "Getting there", hint: "50–79% of recent answers right" },
  { band: "high", label: "Solid", hint: "80% or more of recent answers right" },
];

export type MapNode = {
  id: string;
  kind: "root" | "group" | "concept";
  label: string;
  x: number;
  y: number;
  width: number;
  height: number;
  depth: number;
  order: number;
  documentId?: number;
  topicId?: number | null;
  concept?: Concept;
  progress?: ConceptProgress;
  band: MasteryBand;
  collapsed: boolean;
  hasChildren: boolean;
  count: number;
};

export type MapLink = {
  id: string;
  from: MapNode;
  to: MapNode;
  kind: "branch" | "shared";
};

export type MindMapLayout = {
  nodes: MapNode[];
  links: MapLink[];
  width: number;
  height: number;
  unsorted: number;
};

type TreeNode = Omit<MapNode, "x" | "y" | "depth" | "order" | "collapsed" | "hasChildren" | "count"> & {
  children: TreeNode[];
};

export const PAD = 24;
export const ROOT_W = 220;
export const ROOT_H = 44;
export const GROUP_W = 200;
export const GROUP_H = 36;
export const CONCEPT_W = 240;
export const CONCEPT_H = 30;
export const ROW = 38;
export const BRANCH_GAP = 22;
export const COLUMN_GAP = 66;
export const UNSORTED_ID = "unsorted";

export function masteryBand(mastery: number | null | undefined): MasteryBand {
  if (mastery === null || mastery === undefined) return "unpractised";
  if (mastery < 0.5) return "low";
  if (mastery < 0.8) return "mid";
  return "high";
}

export function masteryLabel(band: MasteryBand) {
  return MASTERY_BANDS.find((entry) => entry.band === band)?.label ?? "";
}

export function displayName(filename: string) {
  return filename.replace(/\.[^.]+$/, "");
}

export function columnX(depth: number) {
  let x = PAD;
  for (let level = 0; level < depth; level += 1) x += widthFor(level) + COLUMN_GAP;
  return x;
}

function widthFor(depth: number) {
  return depth === 0 ? ROOT_W : depth === 1 ? GROUP_W : CONCEPT_W;
}

export function linkPath(link: MapLink) {
  const x1 = link.kind === "shared" ? link.from.x : link.from.x + link.from.width;
  const y1 = link.from.y + link.from.height / 2;
  const x2 = link.kind === "shared" ? link.to.x + link.to.width : link.to.x;
  const y2 = link.to.y + link.to.height / 2;
  const bend = Math.max(40, Math.abs(x2 - x1) / 2);
  const c1 = link.kind === "shared" ? x1 - bend : x1 + bend;
  const c2 = link.kind === "shared" ? x2 + bend : x2 - bend;
  return `M ${x1} ${y1} C ${c1} ${y1}, ${c2} ${y2}, ${x2} ${y2}`;
}

function conceptNode(concept: Concept, progress: Map<number, ConceptProgress>, documentId?: number): TreeNode {
  const row = progress.get(concept.id);
  return {
    id: `concept-${concept.id}`,
    kind: "concept",
    label: concept.name,
    width: CONCEPT_W,
    height: CONCEPT_H,
    documentId,
    topicId: concept.topic_id,
    concept,
    progress: row,
    band: masteryBand(row?.mastery),
    children: [],
  };
}

function groupNode(id: string, label: string, children: TreeNode[], extra: Partial<TreeNode> = {}): TreeNode {
  return { id, kind: "group", label, width: GROUP_W, height: GROUP_H, band: "unpractised", children, ...extra };
}

function byRank(a: Concept, b: Concept) {
  return a.position - b.position || b.chunk_count - a.chunk_count || a.name.localeCompare(b.name);
}

function fileTree(concepts: Concept[], documents: DocumentResponse[], progress: Map<number, ConceptProgress>): TreeNode[] {
  const documentIds = new Set(documents.map((document) => document.id));
  const byDocument = new Map<number, Concept[]>();
  for (const concept of concepts) {
    const primary = concept.document_ids.find((id) => documentIds.has(id));
    if (primary === undefined) continue;
    byDocument.set(primary, [...(byDocument.get(primary) ?? []), concept]);
  }
  return documents
    .filter((document) => byDocument.has(document.id))
    .map((document) =>
      groupNode(
        `doc-${document.id}`,
        displayName(document.filename),
        [...(byDocument.get(document.id) ?? [])]
          .sort((a, b) => b.chunk_count - a.chunk_count || a.name.localeCompare(b.name))
          .map((concept) => conceptNode(concept, progress, document.id)),
        { documentId: document.id }
      )
    );
}

function topicTree(concepts: Concept[], topics: ConceptTopic[], progress: Map<number, ConceptProgress>): { groups: TreeNode[]; unsorted: number } {
  const topicIds = new Set(topics.map((topic) => topic.id));
  const byId = new Map(concepts.map((concept) => [concept.id, concept]));
  const childrenOf = new Map<number, Concept[]>();
  const roots = new Map<number | null, Concept[]>();
  for (const concept of concepts) {
    const topic = concept.topic_id !== null && topicIds.has(concept.topic_id) ? concept.topic_id : null;
    const parent = concept.parent_id !== null ? byId.get(concept.parent_id) : undefined;
    if (topic !== null && parent && parent.topic_id === topic) {
      childrenOf.set(parent.id, [...(childrenOf.get(parent.id) ?? []), concept]);
    } else {
      roots.set(topic, [...(roots.get(topic) ?? []), concept]);
    }
  }
  const visited = new Set<number>();
  const subtree = (concept: Concept): TreeNode => {
    visited.add(concept.id);
    const node = conceptNode(concept, progress);
    node.children = (childrenOf.get(concept.id) ?? [])
      .filter((child) => !visited.has(child.id))
      .sort(byRank)
      .map(subtree);
    return node;
  };
  const groups = topics
    .slice()
    .sort((a, b) => a.position - b.position || a.id - b.id)
    .map((topic) => groupNode(`topic-${topic.id}`, topic.name, (roots.get(topic.id) ?? []).sort(byRank).map(subtree), { topicId: topic.id }))
    .filter((group) => group.children.length > 0);
  const leftovers = concepts.filter((concept) => !visited.has(concept.id)).sort(byRank).map(subtree);
  if (leftovers.length) groups.push(groupNode(UNSORTED_ID, "Unsorted", leftovers, { topicId: null }));
  return { groups, unsorted: leftovers.length };
}

function countConcepts(node: TreeNode): number {
  return node.children.reduce((sum, child) => sum + (child.kind === "concept" ? 1 : 0) + countConcepts(child), 0);
}

export function buildMindMap({
  title,
  mode,
  concepts,
  documents,
  topics,
  progress,
  collapsed,
}: {
  title: string;
  mode: MapMode;
  concepts: Concept[];
  documents: DocumentResponse[];
  topics: ConceptTopic[];
  progress: ConceptProgress[];
  collapsed: Set<string>;
}): MindMapLayout {
  const progressById = new Map(progress.map((row) => [row.concept_id, row]));
  const tree = mode === "file" ? { groups: fileTree(concepts, documents, progressById), unsorted: 0 } : topicTree(concepts, topics, progressById);

  const nodes: MapNode[] = [];
  const links: MapLink[] = [];
  let cursor = PAD;
  let order = 0;

  const place = (node: TreeNode, depth: number): MapNode => {
    const isCollapsed = node.children.length > 0 && collapsed.has(node.id);
    const visible = isCollapsed ? [] : node.children;
    const placed: MapNode = {
      ...node,
      x: columnX(depth),
      y: 0,
      depth,
      order: order++,
      collapsed: isCollapsed,
      hasChildren: node.children.length > 0,
      count: countConcepts(node),
    };
    delete (placed as Partial<TreeNode>).children;
    nodes.push(placed);
    if (!visible.length) {
      placed.y = cursor + (ROW - node.height) / 2;
      cursor += ROW;
      return placed;
    }
    const children = visible.map((child) => place(child, depth + 1));
    const first = children[0];
    const last = children[children.length - 1];
    placed.y = (first.y + first.height / 2 + last.y + last.height / 2) / 2 - node.height / 2;
    for (const child of children) links.push({ id: `branch-${child.id}`, from: placed, to: child, kind: "branch" });
    return placed;
  };

  const groups: MapNode[] = [];
  tree.groups.forEach((group, index) => {
    groups.push(place(group, 1));
    if (index < tree.groups.length - 1) cursor += BRANCH_GAP;
  });

  const contentHeight = groups.length ? cursor - PAD : ROOT_H;
  const root: MapNode = {
    id: "root",
    kind: "root",
    label: title,
    x: columnX(0),
    y: PAD + contentHeight / 2 - ROOT_H / 2,
    width: ROOT_W,
    height: ROOT_H,
    depth: 0,
    order: -1,
    band: "unpractised",
    collapsed: false,
    hasChildren: groups.length > 0,
    count: concepts.length,
  };
  nodes.unshift(root);
  for (const group of groups) links.unshift({ id: `branch-${group.id}`, from: root, to: group, kind: "branch" });

  if (mode === "file") {
    const documentNodes = new Map(nodes.filter((node) => node.kind === "group" && node.documentId !== undefined).map((node) => [node.documentId as number, node]));
    for (const node of nodes) {
      if (node.kind !== "concept" || !node.concept) continue;
      for (const documentId of node.concept.document_ids) {
        const target = documentNodes.get(documentId);
        if (!target || documentId === node.documentId) continue;
        links.push({ id: `shared-${node.id}-${documentId}`, from: node, to: target, kind: "shared" });
      }
    }
  }

  const maxDepth = nodes.reduce((max, node) => Math.max(max, node.depth), 0);
  return {
    nodes,
    links,
    width: columnX(maxDepth) + widthFor(maxDepth) + PAD,
    height: Math.max(contentHeight + PAD * 2, ROOT_H + PAD * 2),
    unsorted: tree.unsorted,
  };
}
