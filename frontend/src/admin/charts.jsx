// Hand-built SVG charts: thin marks, one axis, a tooltip on hover or keyboard focus.
import { useEffect, useRef, useState } from "react";

const H = 190, BOTTOM = 20;

/** The drawing is as wide as its box, so labels keep their size on any screen. */
function useWidth() {
  const ref = useRef(null);
  const [width, setWidth] = useState(600);
  useEffect(() => {
    if (!ref.current || !window.ResizeObserver) return undefined;
    const watch = new ResizeObserver(([entry]) => entry.contentRect.width && setWidth(Math.round(entry.contentRect.width)));
    watch.observe(ref.current);
    return () => watch.disconnect();
  });
  return [ref, width];
}

function Tip({ at, width, children }) {
  return at ? <div className="tip" style={{ left: `${(at.x / width) * 100}%`, top: `${(at.y / H) * 100}%` }}>{children}</div> : null;
}

export function Bars({ data, empty }) {
  const [hover, setHover] = useState(null);
  const [ref, W] = useWidth();
  if (!data.length) return <p className="hint">{empty}</p>;
  const max = Math.max(1, ...data.map((d) => d.value));
  const step = W / data.length, plot = H - BOTTOM - 16;
  return (
    <div className="chart" ref={ref} onMouseLeave={() => setHover(null)}>
      <svg viewBox={`0 0 ${W} ${H}`} role="img"
           aria-label={data.map((d) => `${d.label}: ${d.value}`).join(", ")}>
        {data.map((d, i) => {
          const x = step * i + step / 2, height = (d.value / max) * plot, top = H - BOTTOM - height;
          const show = () => setHover({ x, y: top - 6, text: `${d.label} · ${d.value} booking${d.value === 1 ? "" : "s"}` });
          return (
            <g key={d.label} tabIndex={0} onMouseEnter={show} onFocus={show} onBlur={() => setHover(null)}>
              <rect x={step * i} y={0} width={step} height={H - BOTTOM} fill="transparent" />
              <rect x={x - 4} y={16} width={8} height={plot} rx={4} fill="#eef0fa" />
              {d.value > 0 && <rect x={x - 4} y={top} width={8} height={height} rx={4} fill="#e66a55" />}
              {d.value === max && <text x={x} y={11} textAnchor="middle">{d.value}</text>}
              <text x={x} y={H - 4} textAnchor="middle">{d.label}</text>
            </g>
          );
        })}
      </svg>
      <Tip at={hover} width={W}>{hover?.text}</Tip>
    </div>
  );
}

export function Area({ data, format, empty }) {
  const [hover, setHover] = useState(null);
  const [ref, W] = useWidth();
  if (data.length < 2) return <p className="hint">{empty}</p>;
  const max = Math.max(1, ...data.map((d) => d.value));
  const x = (i) => (i / (data.length - 1)) * W;
  const y = (value) => H - BOTTOM - (value / max) * (H - BOTTOM - 16);
  const line = data.map((d, i) => `${x(i)},${y(d.value)}`).join(" ");
  const move = (event) => {
    const box = event.currentTarget.getBoundingClientRect();
    const i = Math.max(0, Math.min(data.length - 1, Math.round(((event.clientX - box.left) / box.width) * (data.length - 1))));
    setHover({ i, x: x(i), y: y(data[i].value) - 10 });
  };
  const point = hover && data[hover.i];
  return (
    <div className="chart" ref={ref}>
      <svg viewBox={`0 0 ${W} ${H}`} role="img" onMouseMove={move} onMouseLeave={() => setHover(null)}
           aria-label={`Running total reaching ${format(data[data.length - 1].value)}`}>
        <defs>
          <linearGradient id="fill" x1="0" y1="0" x2="0" y2="1">
            <stop offset="0" stopColor="#3a45b8" stopOpacity=".35" />
            <stop offset="1" stopColor="#3a45b8" stopOpacity="0" />
          </linearGradient>
        </defs>
        <rect width={W} height={H} fill="transparent" />
        <line x1="0" x2={W} y1={H - BOTTOM} y2={H - BOTTOM} stroke="#e6e8f4" />
        <polygon points={`0,${H - BOTTOM} ${line} ${W},${H - BOTTOM}`} fill="url(#fill)" />
        <polyline points={line} fill="none" stroke="#3a45b8" strokeWidth="2" strokeLinejoin="round" />
        {hover && <>
          <line x1={hover.x} x2={hover.x} y1="0" y2={H - BOTTOM} stroke="#3a45b8" strokeDasharray="3 3" />
          <circle cx={hover.x} cy={y(point.value)} r="5" fill="#3a45b8" stroke="#fff" strokeWidth="2" />
        </>}
        <text x="0" y={H - 4}>{data[0].label}</text>
        <text x={W} y={H - 4} textAnchor="end">{data[data.length - 1].label}</text>
      </svg>
      <Tip at={hover} width={W}>{point && `${point.label} · ${format(point.value)}`}</Tip>
    </div>
  );
}

/** The legend carries the names and counts, so colour is never the only clue. */
export function Donut({ slices }) {
  const total = slices.reduce((sum, s) => sum + s.value, 0);
  const R = 50, around = 2 * Math.PI * R;
  let used = 0;
  return (
    <div className="donut">
      <svg width="130" height="130" viewBox="0 0 130 130" role="img"
           aria-label={slices.map((s) => `${s.label}: ${s.value}`).join(", ")}>
        <circle cx="65" cy="65" r={R} fill="none" stroke="#eef0fa" strokeWidth="24" />
        {slices.filter((s) => s.value > 0).map((s) => {
          const length = (s.value / total) * around, offset = used;
          used += length;
          // A 2px gap separates neighbours.
          return (
            <circle key={s.label} cx="65" cy="65" r={R} fill="none" stroke={s.color} strokeWidth="24"
                    strokeDasharray={`${Math.max(0, length - (length < around ? 2 : 0))} ${around}`}
                    strokeDashoffset={-offset} transform="rotate(-90 65 65)">
              <title>{`${s.label}: ${s.value} (${Math.round((100 * s.value) / total)}%)`}</title>
            </circle>
          );
        })}
        <text x="65" y="71" textAnchor="middle" style={{ fontSize: 18, fontWeight: 600, fill: "#1c1e33" }}>{total}</text>
      </svg>
      <ul className="legend">
        {slices.map((s) => (
          <li key={s.label}><i style={{ background: s.color }} />{s.label}<b>{s.value}</b></li>
        ))}
      </ul>
    </div>
  );
}
