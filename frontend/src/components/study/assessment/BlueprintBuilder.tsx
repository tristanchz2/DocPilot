import React from "react";
import { DndContext, KeyboardSensor, PointerSensor, closestCenter, useSensor, useSensors, type DragEndEvent } from "@dnd-kit/core";
import { SortableContext, arrayMove, sortableKeyboardCoordinates, useSortable, verticalListSortingStrategy } from "@dnd-kit/sortable";
import { CSS } from "@dnd-kit/utilities";
import type { Blueprint, BlueprintSection, QuestionKind } from "../../../types";
import { ChevronSvg, CloseSvg, PlusSvg } from "../../common/Icons";

export const KIND_LABELS: Record<QuestionKind, string> = { mcq: "Multiple choice", true_false: "True / false", short: "Short answer", long: "Extended answer" };
const KIND_ORDER: QuestionKind[] = ["mcq", "true_false", "short", "long"];
const DEFAULT_MARKS: Record<QuestionKind, number> = { mcq: 1, true_false: 1, short: 3, long: 8 };

type Card = { id: string; section: BlueprintSection };

let serial = 0;
function nextId() {
  serial += 1;
  return `section-${serial}`;
}

export function blankSection(kind: QuestionKind): BlueprintSection {
  return { kind, count: kind === "long" ? 1 : 5, marks: DEFAULT_MARKS[kind], title: "", instructions: "", options: 4, word_limit: null, concept_ids: null };
}

export function totalMarks(sections: BlueprintSection[]) {
  return sections.reduce((sum, section) => sum + section.count * section.marks, 0);
}

export function totalQuestions(sections: BlueprintSection[]) {
  return sections.reduce((sum, section) => sum + section.count, 0);
}

function SectionCard({
  card,
  index,
  total,
  onChange,
  onRemove,
  onMove,
}: {
  card: Card;
  index: number;
  total: number;
  onChange: (section: BlueprintSection) => void;
  onRemove: () => void;
  onMove: (direction: -1 | 1) => void;
}) {
  const { attributes, listeners, setNodeRef, setActivatorNodeRef, transform, transition, isDragging } = useSortable({ id: card.id });
  const [more, setMore] = React.useState(false);
  const section = card.section;
  const update = (patch: Partial<BlueprintSection>) => onChange({ ...section, ...patch });
  const label = section.title || `${KIND_LABELS[section.kind]} section`;
  return (
    <li
      ref={setNodeRef}
      className={`asm-card ${isDragging ? "dragging" : ""}`}
      style={{ transform: CSS.Transform.toString(transform), transition }}
      aria-label={`Section ${index + 1}: ${label}`}
    >
      <div className="asm-card-row">
        <button type="button" className="asm-grip" ref={setActivatorNodeRef} aria-label={`Drag section ${index + 1} to reorder`} {...attributes} {...listeners}>
          <span />
          <span />
          <span />
        </button>
        <span className="asm-card-number">{index + 1}</span>
        <select value={section.kind} aria-label={`Question type for section ${index + 1}`} onChange={(event) => update({ kind: event.target.value as QuestionKind, marks: DEFAULT_MARKS[event.target.value as QuestionKind] })}>
          {KIND_ORDER.map((kind) => (
            <option key={kind} value={kind}>
              {KIND_LABELS[kind]}
            </option>
          ))}
        </select>
        <label className="asm-field">
          <span>Questions</span>
          <input type="number" min={1} max={20} value={section.count} aria-label={`Questions in section ${index + 1}`} onChange={(event) => update({ count: Math.min(20, Math.max(1, Number(event.target.value) || 1)) })} />
        </label>
        <label className="asm-field">
          <span>Marks each</span>
          <input type="number" min={1} max={20} value={section.marks} aria-label={`Marks per question in section ${index + 1}`} onChange={(event) => update({ marks: Math.min(20, Math.max(1, Number(event.target.value) || 1)) })} />
        </label>
        <div className="asm-card-tools">
          <button type="button" onClick={() => onMove(-1)} disabled={index === 0} aria-label={`Move section ${index + 1} up`}>
            <ChevronSvg direction="up" />
          </button>
          <button type="button" onClick={() => onMove(1)} disabled={index === total - 1} aria-label={`Move section ${index + 1} down`}>
            <ChevronSvg direction="down" />
          </button>
          <button type="button" onClick={onRemove} aria-label={`Remove section ${index + 1}`}>
            <CloseSvg />
          </button>
        </div>
      </div>
      <button type="button" className="asm-more" aria-expanded={more} onClick={() => setMore(!more)}>
        {more ? "Hide details" : "Title, instructions and limits"}
      </button>
      {more && (
        <div className="asm-card-details">
          <label className="asm-field wide">
            <span>Section title</span>
            <input value={section.title} maxLength={120} placeholder={`Part ${String.fromCharCode(65 + index)}`} onChange={(event) => update({ title: event.target.value })} />
          </label>
          <label className="asm-field wide">
            <span>Instructions for the student and the generator</span>
            <input value={section.instructions} maxLength={300} placeholder="e.g. Answer with reference to the lecture examples" onChange={(event) => update({ instructions: event.target.value })} />
          </label>
          {section.kind === "mcq" && (
            <label className="asm-field">
              <span>Options</span>
              <input type="number" min={2} max={6} value={section.options} onChange={(event) => update({ options: Math.min(6, Math.max(2, Number(event.target.value) || 4)) })} />
            </label>
          )}
          {(section.kind === "short" || section.kind === "long") && (
            <label className="asm-field">
              <span>Word limit</span>
              <input
                type="number"
                min={10}
                max={2000}
                value={section.word_limit ?? ""}
                placeholder="none"
                onChange={(event) => update({ word_limit: event.target.value ? Math.min(2000, Math.max(10, Number(event.target.value))) : null })}
              />
            </label>
          )}
        </div>
      )}
    </li>
  );
}

export function BlueprintBuilder({
  initial,
  templateName,
  notes = [],
  busy,
  onGenerate,
  onCancel,
}: {
  initial: Blueprint;
  templateName?: string;
  notes?: string[];
  busy: boolean;
  onGenerate: (blueprint: Blueprint) => void;
  onCancel: () => void;
}) {
  const [title, setTitle] = React.useState(initial.title);
  const [duration, setDuration] = React.useState(initial.duration_minutes);
  const [cards, setCards] = React.useState<Card[]>(() => initial.sections.map((section) => ({ id: nextId(), section })));
  const sensors = useSensors(useSensor(PointerSensor, { activationConstraint: { distance: 4 } }), useSensor(KeyboardSensor, { coordinateGetter: sortableKeyboardCoordinates }));

  function onDragEnd(event: DragEndEvent) {
    const { active, over } = event;
    if (!over || active.id === over.id) return;
    setCards((current) => arrayMove(current, current.findIndex((card) => card.id === active.id), current.findIndex((card) => card.id === over.id)));
  }

  function move(index: number, direction: -1 | 1) {
    const target = index + direction;
    if (target < 0 || target >= cards.length) return;
    setCards((current) => arrayMove(current, index, target));
  }

  const sections = cards.map((card) => card.section);
  const questions = totalQuestions(sections);
  const marks = totalMarks(sections);

  return (
    <form
      className="asm-builder"
      aria-label={templateName ? "Confirm the template" : "Build an assessment"}
      onSubmit={(event) => {
        event.preventDefault();
        if (!cards.length || busy) return;
        onGenerate({ title: title.trim(), duration_minutes: duration, sections });
      }}
    >
      {templateName && (
        <div className="asm-template-note" role="status">
          <strong>Read from {templateName}.</strong> Check the sections below, then generate.
          {notes.length > 0 && (
            <ul>
              {notes.map((note) => (
                <li key={note}>{note}</li>
              ))}
            </ul>
          )}
        </div>
      )}
      <div className="asm-head">
        <label className="asm-field grow">
          <span>Title</span>
          <input value={title} maxLength={200} placeholder="e.g. Week 6 mock exam" onChange={(event) => setTitle(event.target.value)} aria-label="Assessment title" />
        </label>
        <label className="asm-field">
          <span>Time limit (min)</span>
          <input type="number" min={0} max={240} value={duration} aria-label="Time limit in minutes" onChange={(event) => setDuration(Math.min(240, Math.max(0, Number(event.target.value) || 0)))} />
        </label>
      </div>
      <p className="study-summary">Drag the sections into the order you want the paper to follow. Every question is written from your files and checked against its source passages.</p>
      <DndContext sensors={sensors} collisionDetection={closestCenter} onDragEnd={onDragEnd}>
        <SortableContext items={cards.map((card) => card.id)} strategy={verticalListSortingStrategy}>
          <ol className="asm-cards" aria-label="Sections">
            {cards.map((card, index) => (
              <SectionCard
                key={card.id}
                card={card}
                index={index}
                total={cards.length}
                onChange={(section) => setCards((current) => current.map((entry) => (entry.id === card.id ? { ...entry, section } : entry)))}
                onRemove={() => setCards((current) => current.filter((entry) => entry.id !== card.id))}
                onMove={(direction) => move(index, direction)}
              />
            ))}
          </ol>
        </SortableContext>
      </DndContext>
      <div className="asm-add" role="group" aria-label="Add a section">
        {KIND_ORDER.map((kind) => (
          <button type="button" key={kind} onClick={() => setCards((current) => [...current, { id: nextId(), section: blankSection(kind) }])} disabled={cards.length >= 10}>
            <PlusSvg /> {KIND_LABELS[kind]}
          </button>
        ))}
      </div>
      <footer className="asm-footer">
        <span>
          {questions} question{questions === 1 ? "" : "s"} · {marks} mark{marks === 1 ? "" : "s"}
          {duration ? ` · ${duration} min` : " · untimed"}
        </span>
        <button type="button" className="study-secondary" onClick={onCancel} disabled={busy}>
          Cancel
        </button>
        <button type="submit" className="study-generate" disabled={busy || !cards.length}>
          {busy ? "Generating…" : "Generate the paper"}
        </button>
      </footer>
    </form>
  );
}
