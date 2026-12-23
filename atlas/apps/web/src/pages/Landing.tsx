import { useState } from "react";
import { Link } from "react-router-dom";

import { MotionButton } from "../components/AuthFrame";
import { FlowLines } from "../components/FlowLines";
import type { FlowShape } from "../components/FlowLines";

import "../styles/landing.css";

const SHAPES: readonly FlowShape[] = ["river", "converge", "orbit", "fan"];

const CAPABILITIES = [
  {
    title: "Forecasts you can trace",
    text: "Every forecast shows the model that made it, the baseline it was tested against and its measured error on past weeks.",
  },
  {
    title: "Orders that explain themselves",
    text: "Each quantity states the stock position, lead time, pack size, minimum order and budget that produced it.",
  },
  {
    title: "People approve, always",
    text: "Planners test scenarios and override with a reason. Someone else approves. ATLAS never sends a purchase order.",
  },
];

const STEPS = [
  { title: "Import", text: "Load sales, stock, supplier and open-order files. Bad rows are listed, never guessed." },
  { title: "Forecast", text: "Models compete on held-out weeks for each product and site." },
  { title: "Plan", text: "Stock position and supplier rules turn demand into order quantities." },
  { title: "Approve", text: "Review the reasons, sign off a fixed version and export it." },
];

export default function Landing() {
  const [paused, setPaused] = useState(false);
  return (
    <div className="landing" data-theme="dark">
      <FlowLines shapes={SHAPES} paused={paused} lines={28} width={1100} height={760} className="landing-art" />

      <header className="landing-top">
        <span className="landing-mark">ATLAS</span>
        <MotionButton paused={paused} onChange={setPaused} />
      </header>

      <main>
        <section className="landing-hero">
          <h1>Know what to reorder, and why.</h1>
          <p>
            ATLAS turns sales history into a forecast, the forecast into a stock position, and the position into a purchase
            plan that fits your suppliers and budget. A person approves every plan.
          </p>
          <Link className="btn btn-primary landing-cta" to="/">
            Open the workspace
          </Link>
          <p className="landing-note">First-party demonstration with synthetic data · Odysseon Technologies</p>
        </section>

        <section className="landing-capabilities" aria-label="What it does">
          {CAPABILITIES.map(({ title, text }) => (
            <div key={title}>
              <h2>{title}</h2>
              <p>{text}</p>
            </div>
          ))}
        </section>

        <section className="landing-how">
          <h2>How it works</h2>
          <ol>
            {STEPS.map(({ title, text }) => (
              <li key={title}>
                <h3>{title}</h3>
                <p>{text}</p>
              </li>
            ))}
          </ol>
        </section>
      </main>

      <footer className="landing-foot">
        <p>
          <strong>Odysseon Technologies</strong>
          <span>Engineering the Next Frontier</span>
        </p>
        <p>
          <a href="https://odysseontech.pages.dev">odysseontech.pages.dev</a>
          <a href="mailto:odysseontechnologies@gmail.com">odysseontechnologies@gmail.com</a>
        </p>
      </footer>
    </div>
  );
}
