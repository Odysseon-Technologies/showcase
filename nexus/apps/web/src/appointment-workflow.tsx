import { useId, useState } from "react";
import workflow from "./appointment-workflow.json";
import { CobaltLinework } from "./cobalt-linework";
import { Icon } from "./ui";
import "./appointment-workflow.css";

const destinations = {
  schedule: "Open Schedule",
  today: "Open Today",
  waitlist: "Open Waitlist",
} as const;
export type WorkflowDestination = keyof typeof destinations;
type Stage = (typeof workflow.nodes)[number];

const stages = workflow.nodes.filter((node) => node.id !== "today");
const today = workflow.nodes.find((node) => node.id === "today")!;
const routes = workflow.links.filter((link) => link.type !== "staff");
const staffRoutes = workflow.links.filter((link) => link.type === "staff");
const stagePosition = (id: string) => ((stages.findIndex((stage) => stage.id === id) + .5) / stages.length) * 100;

export function AppointmentWorkflow({ onOpen }: { onOpen: (screen: WorkflowDestination) => void }) {
  const arrowId = useId();
  const [selected, setSelected] = useState(workflow.nodes[0]);

  function details(stage: Stage, className: string) {
    const screen = stage.screen as WorkflowDestination;
    const outgoing = workflow.links.filter((link) => link.from === stage.id);
    return <section className={"workflow-details " + className} aria-label="Selected stage" aria-live="polite">
      <div className="workflow-detail-copy">
        <h2>{stage.label}</h2>
        <p>{stage.detail}</p>
        <button type="button" className="primary workflow-destination" onClick={() => onOpen(screen)}>
          {destinations[screen]}<Icon name="arrow" />
        </button>
      </div>
      {outgoing.length > 0 && <ul className="workflow-detail-links" aria-label="Connected stages">
        {outgoing.map((link) => {
          const next = workflow.nodes.find((node) => node.id === link.to);
          return next && <li key={next.id}>
            <button type="button" onClick={() => {
              setSelected(next);
              document.getElementById(arrowId + "-" + next.id)?.focus();
            }}><span><strong>{next.label}</strong><small>{link.label}</small></span><Icon name="arrow" /></button>
          </li>;
        })}
      </ul>}
    </section>;
  }

  return <section className="workflow" aria-labelledby="workflow-title">
    <div className="workflow-heading">
      <div><h1 id="workflow-title">Appointment workflow</h1>
        <p>Select a stage to see what happens and where to go next.</p></div>
      <CobaltLinework className="workflow-linework" />
    </div>

    <figure className="workflow-figure" aria-label="Booking, reminder and waitlist routes">
      <div className="workflow-route-map">
        <svg viewBox="0 0 800 102" preserveAspectRatio="none" aria-hidden="true">
          <defs><marker id={arrowId} markerWidth="8" markerHeight="8" refX="7" refY="4"
            orient="auto" markerUnits="userSpaceOnUse">
            <path d="M1,1 L7,4 L1,7" />
          </marker></defs>
          {routes.map((route) => {
            const start = stagePosition(route.from) * 8;
            const end = stagePosition(route.to) * 8 - 7;
            const path = route.type === "direct"
              ? "M" + start + " 94 C" + (start + 45) + " 20 " + (end - 55) + " 20 " + end + " 88"
              : "M" + start + " 94 H" + end;
            const linked = selected.id === route.from || selected.id === route.to;
            return <path key={route.from + route.to} d={path} markerEnd={"url(#" + arrowId + ")"}
              className={route.type === "direct" ? "workflow-bypass" : undefined} data-linked={linked}
              vectorEffect="non-scaling-stroke" />;
          })}
          {stages.map((stage) => <circle key={stage.id} cx={stagePosition(stage.id) * 8}
            cy="94" r="5" data-selected={stage.id === selected.id} vectorEffect="non-scaling-stroke" />)}
        </svg>
        {routes.map((route) => <span key={route.from + route.to}
          className={route.type === "direct" ? "workflow-bypass-label" : "workflow-route-label"}
          style={{ left: (stagePosition(route.from) + stagePosition(route.to)) / 2 + "%" }}>{route.label}</span>)}
      </div>
      <ol className="workflow-stages">
        {stages.map((stage) => {
          const incoming = routes.find((route) => route.to === stage.id && route.type === "step");
          const bypass = routes.find((route) => route.to === stage.id && route.type === "direct");
          return <li key={stage.id}>
            {incoming && <p className="workflow-mobile-route">{incoming.label}</p>}
            <button id={arrowId + "-" + stage.id} type="button" className="workflow-stage-button"
              aria-pressed={stage.id === selected.id} onClick={() => setSelected(stage)}>
              <strong>{stage.label}</strong><Icon name="arrow" />
            </button>
            <p>{stage.description}</p>
            {bypass && <p className="workflow-mobile-route">Direct cancellations also enter the waitlist.</p>}
            {selected.id === stage.id && details(stage, "workflow-details-inline")}
          </li>;
        })}
      </ol>
    </figure>

    {selected.id !== today.id && details(selected, "workflow-details-wide")}
    <section className="workflow-today" aria-label={today.label}>
      <div className="workflow-today-heading">
        <button id={arrowId + "-" + today.id} type="button" className="workflow-today-link"
          aria-pressed={selected.id === today.id} onClick={() => setSelected(today)}>
          <strong>{today.label}</strong><Icon name="arrow" />
        </button>
        <p>{today.description}</p>
      </div>
      <ul>
        {staffRoutes.map((route) => <li key={route.from}>
          <span>{stages.find((stage) => stage.id === route.from)?.label}</span>
          <strong>{route.label}</strong>
        </li>)}
      </ul>
    </section>
    {selected.id === today.id && details(today, "")}
  </section>;
}
