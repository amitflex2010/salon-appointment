// The picture and wording beside the sign-in form. All drawn here: nothing is fetched.

function Salon() {
  return (
    <svg className="art" viewBox="0 0 520 440" role="img" aria-label="A salon mirror, scissors, comb and a booked appointment">
      <defs>
        <linearGradient id="glass" x1="0" y1="0" x2="1" y2="1">
          <stop offset="0" stopColor="#ffffff" stopOpacity=".95" />
          <stop offset="1" stopColor="#c9d2ff" stopOpacity=".85" />
        </linearGradient>
        <linearGradient id="steel" x1="0" y1="0" x2="1" y2="1">
          <stop offset="0" stopColor="#ffffff" />
          <stop offset="1" stopColor="#aab3e6" />
        </linearGradient>
      </defs>

      <circle cx="270" cy="220" r="190" fill="#ffffff" opacity=".07" />
      <circle cx="270" cy="220" r="140" fill="#ffffff" opacity=".07" />

      {/* mirror */}
      <rect x="180" y="205" width="22" height="200" rx="11" fill="#ffa999" opacity=".0" />
      <ellipse cx="270" cy="200" rx="118" ry="152" fill="#ffe4d6" />
      <ellipse cx="270" cy="200" rx="103" ry="137" fill="url(#glass)" />
      <path d="M205 120c30-26 70-34 104-24" stroke="#fff" strokeWidth="9" strokeLinecap="round" fill="none" opacity=".9" />
      <path d="M200 160c6-12 14-22 24-30" stroke="#fff" strokeWidth="6" strokeLinecap="round" fill="none" opacity=".7" />
      {/* reflection: a stylist's chair and a smiling client */}
      <circle cx="270" cy="170" r="30" fill="#232b91" opacity=".9" />
      <path d="M236 168c0-24 15-40 34-40s34 16 34 40c-8-16-20-22-34-22s-26 6-34 22z" fill="#3a45b8" />
      <path d="M222 292c4-42 24-66 48-66s44 24 48 66z" fill="#e66a55" />
      <path d="M262 186c5 5 11 5 16 0" stroke="#ffe4d6" strokeWidth="3" strokeLinecap="round" fill="none" />
      <circle cx="259" cy="174" r="2.6" fill="#ffe4d6" /><circle cx="281" cy="174" r="2.6" fill="#ffe4d6" />
      {/* stand */}
      <rect x="258" y="352" width="24" height="46" rx="8" fill="#ffe4d6" />
      <rect x="214" y="394" width="112" height="16" rx="8" fill="#ffa999" />

      {/* scissors */}
      <g transform="translate(70 250) rotate(-24)">
        <rect x="0" y="-5" width="150" height="10" rx="5" fill="url(#steel)" transform="rotate(14)" />
        <rect x="0" y="-5" width="150" height="10" rx="5" fill="url(#steel)" transform="rotate(-14)" />
        <circle cx="-14" cy="-30" r="20" fill="none" stroke="#ffa999" strokeWidth="9" />
        <circle cx="-14" cy="30" r="20" fill="none" stroke="#ffa999" strokeWidth="9" />
        <circle cx="26" cy="0" r="5" fill="#232b91" />
      </g>

      {/* comb */}
      <g transform="translate(364 330) rotate(-12)">
        <rect width="132" height="30" rx="9" fill="#dfe6ff" />
        {Array.from({ length: 11 }, (_, i) => (
          <rect key={i} x={8 + i * 11} y="26" width="5" height="26" rx="2.5" fill="#dfe6ff" />
        ))}
      </g>

      {/* appointment card */}
      <g transform="translate(330 70) rotate(5)">
        <rect width="168" height="96" rx="16" fill="#fff" />
        <rect width="168" height="28" rx="16" fill="#e66a55" />
        <rect y="14" width="168" height="14" fill="#e66a55" />
        <circle cx="26" cy="14" r="4" fill="#fff" /><circle cx="142" cy="14" r="4" fill="#fff" />
        <rect x="16" y="42" width="86" height="9" rx="4.5" fill="#1c1e33" opacity=".85" />
        <rect x="16" y="58" width="58" height="8" rx="4" fill="#6c6f87" opacity=".5" />
        <circle cx="136" cy="62" r="17" fill="#1f9d8a" />
        <path d="M127 62l6 6 11-12" stroke="#fff" strokeWidth="4" strokeLinecap="round" strokeLinejoin="round" fill="none" />
      </g>

      {/* sparkles */}
      {[[96, 120, 14], [452, 250, 11], [150, 372, 10], [440, 40, 9]].map(([x, y, r]) => (
        <path key={`${x}${y}`} transform={`translate(${x} ${y})`} fill="#ffe4d6"
              d={`M0 ${-r}C2 -3 3 -2 ${r} 0 3 2 2 3 0 ${r} -2 3 -3 2 ${-r} 0 -3 -2 -2 -3 0 ${-r}z`} />
      ))}
      <circle cx="70" cy="60" r="6" fill="#ffa999" /><circle cx="486" cy="190" r="5" fill="#dfe6ff" />
    </svg>
  );
}

const POINTS = ["Bookings, clients and reports in one place", "Appointments copied to your Google Calendar", "Reminders and confirmations sent for you"];

/** Brand panel plus the sign-in card; both sign-in screens use it. */
export function AuthShell({ children }) {
  return (
    <main className="auth">
      <section className="hero" aria-label="About this app">
        <div className="logo">Salon<span>.</span></div>
        <Salon />
        <h2>Run your salon,<br />not your inbox.</h2>
        <ul>
          {POINTS.map((point) => (
            <li key={point}>
              <svg width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2.4"
                   strokeLinecap="round" strokeLinejoin="round" aria-hidden="true"><path d="M5 12.5l4.500 4.500L19 7.500" /></svg>
              {point}
            </li>
          ))}
        </ul>
      </section>
      <section className="panel">{children}</section>
    </main>
  );
}
