import { useState } from "react";
import { createRoot } from "react-dom/client";
import {
  Armchair,
  ArrowRight,
  CheckCircle2,
  CircleAlert,
  Layers,
  LockKeyhole,
  RotateCcw,
} from "lucide-react";
import "@fontsource-variable/inter";
import { examples } from "./demoCases";
import "./demo.css";

const rupees = (value: number) => "₹" + value.toLocaleString("en-IN");

export default function Demo() {
  const [index, select] = useState(0);
  const item = examples[index];
  const total = rupees(10 * item.price);
  const checks = [
    [
      "quantity",
      "Receipt",
      item.accepted === 8 ? "GRN-98" : "GRN-98 + GRN-99",
      item.accepted + " of 10 received",
    ],
    [
      "price",
      "Unit price",
      "Policy §4.2 · " + item.tolerance + "% limit",
      item.price === 5000 ? "Agreed rate" : "4% above order",
    ],
    [
      "budget",
      "Budget",
      "FIN-01 · Operations",
      rupees(item.available) + " free",
    ],
  ] as const;
  return (
    <>
      <header>
        <div className="logo">
          <Layers size={26} />
          LedgerFlow
        </div>
        <a href="/login">
          Workspace sign-in <ArrowRight size={16} />
        </a>
      </header>
      <main>
        <div className="kicker">
          <LockKeyhole size={14} /> Read-only demo · Fictional data
        </div>
        <h1>Invoice review</h1>
        <p>
          Explore four precomputed outcomes for the same chair order. No uploads
          or live processing.
        </p>
        <nav aria-label="Invoice scenarios">
          {examples.map((example, i) => (
            <button
              key={example.title}
              aria-pressed={index === i}
              onClick={() => select(i)}
            >
              <span>0{i + 1}</span>
              {example.title}
            </button>
          ))}
        </nav>
        <div className="spread">
          <article aria-label="Sample invoice">
            <div className="line">
              <strong className="vendor">
                <Armchair size={25} /> Office Supplies
              </strong>
              <b>INV-49</b>
            </div>
            <div className="line parties">
              <div>
                <small>Bill to</small>
                {item.buyer}
              </div>
              <div>
                <small>Invoice date</small>15 Jan 2027
              </div>
            </div>
            <div className="line goods">
              <div>
                Office chair<small>CHAIR-1</small>
              </div>
              <div>
                10 × {rupees(item.price)}
                <small>INR per chair</small>
              </div>
            </div>
            <div className="line total">
              <span>Invoice total</span>
              <strong>{total}</strong>
            </div>
            <div className="order">
              <small>Approved purchase order · PO-101</small>
              <div className="line">
                10 × ₹5,000 <b>₹50,000</b>
              </div>
            </div>
            <small>Illustrative invoice · Excludes taxes and freight</small>
          </article>
          <section aria-live="polite" aria-atomic="true">
            <div className="line">
              <h2>Review checks</h2>
              <strong className={item.findings.length ? "flag" : "clear"}>
                {item.route}
              </strong>
            </div>
            {checks.map(([key, label, source, value]) => {
              const flagged = item.findings.includes(key);
              return (
                <div key={key} className="line check">
                  <div>
                    {label}
                    <small>{source}</small>
                  </div>
                  <b className={flagged ? "flag" : "clear"}>
                    {value}
                    {flagged ? (
                      <CircleAlert aria-label="Exception" size={17} />
                    ) : (
                      <CheckCircle2 aria-label="Within limits" size={17} />
                    )}
                  </b>
                </div>
              );
            })}
            <p>{item.explanation}</p>
            <p>
              <b>Next step</b> {item.next}
            </p>
          </section>
        </div>
        <div className="line controls">
          <button onClick={() => select(0)} disabled={index === 0}>
            <RotateCcw size={15} /> Reset demo
          </button>
          <button onClick={() => select((index + 1) % examples.length)}>
            {index === examples.length - 1 ? "First scenario" : "Next scenario"}{" "}
            <ArrowRight size={17} />
          </button>
        </div>
      </main>
      <footer>
        InvoiceGuard flags anomalies for human review. It does not determine
        fraud.
      </footer>
    </>
  );
}

createRoot(document.getElementById("root")!).render(<Demo />);
