"use client";

import * as React from "react";

type CustomCssProperties = React.CSSProperties & {
  [key: `--${string}`]: string | number;
};

const BUBBLE_COUNT = 14;
const PARTICLE_COUNT = 22;

function bubbleStyles(index: number) {
  const sizes = [28, 40, 52, 34, 46, 38, 30, 44, 36, 48, 42, 32, 50, 40];
  const xs = [120, 300, 520, 720, 880, 180, 620, 260, 800, 400, 900, 340, 700, 160];
  const ys = [820, 700, 900, 760, 850, 680, 740, 660, 800, 720, 880, 780, 640, 830];
  const durations = [10, 13, 9, 11, 12, 14, 10, 11, 9, 13, 12, 10, 11, 13];
  const delays = [0, 2, 4, 6, 8, 1, 3, 5, 7, 9, 11, 13, 15, 17];
  const opacities = [0.35, 0.45, 0.3, 0.4, 0.35, 0.5, 0.4, 0.3, 0.45, 0.35, 0.4, 0.5, 0.3, 0.4];

  const size = sizes[index % sizes.length];
  const x = xs[index % xs.length];
  const y = ys[index % ys.length];
  const duration = durations[index % durations.length];
  const delay = delays[index % delays.length];
  const opacity = opacities[index % opacities.length];

  return {
    size,
    x,
    y,
    duration,
    delay,
    opacity,
    sway: (index % 3) * 12 + 10,
  };
}

function particleStyles(index: number) {
  const xs = [100, 220, 360, 480, 620, 760, 880, 140, 280, 540, 700, 860, 180, 340, 460, 600, 740, 900, 120, 260, 420];
  const ys = [120, 200, 160, 240, 180, 220, 140, 300, 260, 320, 280, 340, 200, 240, 180, 220, 260, 160, 300, 220, 280];
  const durations = [6, 8, 7, 9, 7, 6, 8, 7, 9, 6, 8, 7, 9, 6, 8, 7, 6, 8, 7, 9, 6];
  const delays = [0, 1, 2, 3, 4, 5, 6, 7, 8, 9, 10, 11, 12, 13, 14, 15, 16, 17, 18, 19, 20];
  const opacities = [0.4, 0.5, 0.45, 0.35, 0.5, 0.4, 0.45, 0.35, 0.5, 0.4, 0.45, 0.35, 0.5, 0.4, 0.45, 0.35, 0.5, 0.4, 0.45, 0.35, 0.5];

  return {
    x: xs[index % xs.length],
    y: ys[index % ys.length],
    duration: durations[index % durations.length],
    delay: delays[index % delays.length],
    opacity: opacities[index % opacities.length],
  };
}

export default function OceanBackground({
  className,
}: {
  className?: string;
}) {
  const bubbles = React.useMemo(
    () => Array.from({ length: BUBBLE_COUNT }, (_, i) => bubbleStyles(i)),
    [],
  );

  const particles = React.useMemo(
    () => Array.from({ length: PARTICLE_COUNT }, (_, i) => particleStyles(i)),
    [],
  );

  return (
    <div
      className={[
        "fixed inset-0 z-0 pointer-events-none overflow-hidden",
        className,
      ]
        .filter(Boolean)
        .join(" ")
        .trim()}
      aria-hidden="true"
    >
      <svg
        className="absolute inset-0 w-full h-full"
        viewBox="0 0 1000 1000"
        xmlns="http://www.w3.org/2000/svg"
        preserveAspectRatio="xMidYMid slice"
      >
        <defs>
          <linearGradient id="oceanDepth" x1="0" y1="0" x2="0" y2="1">
            <stop offset="0%" stopColor="#02040a" />
            <stop offset="22%" stopColor="#070c1a" />
            <stop offset="55%" stopColor="#0f172a" />
            <stop offset="100%" stopColor="#1e293b" />
          </linearGradient>

          <linearGradient id="lightGlow" x1="0" y1="0" x2="1" y2="1">
            <stop offset="0%" stopColor="#3b82f6" stopOpacity="0.35" />
            <stop offset="40%" stopColor="#60a5fa" stopOpacity="0.15" />
            <stop offset="100%" stopColor="#3b82f6" stopOpacity="0" />
          </linearGradient>

          <linearGradient id="fishBody" x1="0" y1="0" x2="1" y2="1">
            <stop offset="0%" stopColor="#0b1120" />
            <stop offset="30%" stopColor="#14213d" />
            <stop offset="65%" stopColor="#1e3a5f" />
            <stop offset="100%" stopColor="#0f172a" />
          </linearGradient>

          <radialGradient id="mouthGlow" cx="50%" cy="50%" r="50%">
            <stop offset="0%" stopColor="#475569" stopOpacity="0.55" />
            <stop offset="60%" stopColor="#0f172a" stopOpacity="0.35" />
            <stop offset="100%" stopColor="#02040a" stopOpacity="0" />
          </radialGradient>

          <linearGradient id="eyeIris" x1="0" y1="0" x2="0" y2="1">
            <stop offset="0%" stopColor="#f59e0b" />
            <stop offset="100%" stopColor="#b45309" />
          </linearGradient>

          <filter id="softGlow" x="-50%" y="-50%" width="200%" height="200%">
            <feGaussianBlur stdDeviation="14" result="blur" />
            <feComposite in="SourceGraphic" in2="blur" operator="over" />
          </filter>

          <filter id="rayBlur" x="-50%" y="-50%" width="200%" height="200%">
            <feGaussianBlur stdDeviation="26" />
          </filter>
        </defs>

        <rect width="1000" height="1000" fill="url(#oceanDepth)" />

        <g filter="url(#rayBlur)" opacity="0.55">
          <rect
            x="120"
            y="-120"
            width="120"
            height="1160"
            fill="url(#lightGlow)"
            transform="rotate(-20 180 0)"
          />
          <rect
            x="760"
            y="-160"
            width="120"
            height="1160"
            fill="url(#lightGlow)"
            transform="rotate(20 820 0)"
          />
          <rect
            x="420"
            y="-200"
            width="100"
            height="1200"
            fill="url(#lightGlow)"
            transform="rotate(-10 470 0)"
          />
        </g>

        <g id="bubbles">
          {bubbles.map(({ size, x, y, duration, delay, opacity, sway }, i) => {
            const cx = x + size / 2;
            const cy = y + size / 2;

            const circleStyle: CustomCssProperties = {
              "--b-sway": `${sway}px`,
              "--b-opacity": String(opacity),
              animation: `bubbleRise ${duration}s ease-in-out ${delay}s infinite`,
              transformOrigin: `${cx}px ${cy}px`,
            };

            return (
              <circle
                key={`bubble-${i}`}
                cx={cx}
                cy={cy}
                r={size / 2}
                fill="#ffffff"
                fillOpacity={opacity}
                style={circleStyle}
              />
            );
          })}
        </g>

        <g id="particles">
          {particles.map(({ x, y, duration, delay, opacity }, i) => (
            <circle
              key={`particle-${i}`}
              cx={x}
              cy={y}
              r={1.6}
              fill="#60a5fa"
              fillOpacity={opacity}
              style={{
                animation: `particleDrift ${duration}s ease-in-out ${delay}s infinite alternate`,
              }}
            />
          ))}
        </g>

        <g id="fish" filter="url(#softGlow)">
          {/* Tail fin (behind body) */}
          <path
            d="M 500 700 Q 430 760 500 820 Q 570 760 500 700"
            fill="#0f172a"
            opacity="0.55"
          />
          <path
            d="M 500 700 Q 455 735 500 790 Q 545 735 500 700"
            fill="#1e293b"
            opacity="0.45"
          />

          {/* Body torso */}
          <ellipse
            cx="500"
            cy="620"
            rx="270"
            ry="185"
            fill="url(#fishBody)"
          />

          {/* Dorsal fin */}
          <path
            d="M 390 480 Q 460 410 530 480 Q 500 460 500 480"
            fill="#0f172a"
            opacity="0.7"
          />
          <path
            d="M 410 490 Q 475 450 540 490 Q 500 475 500 490"
            fill="#1e293b"
            opacity="0.55"
          />

          {/* Pectoral fins */}
          <path
            d="M 220 540 Q 150 560 190 620 Q 230 580 220 540"
            fill="#0f172a"
            opacity="0.65"
          />
          <path
            d="M 230 560 Q 180 575 215 615 Q 245 575 230 560"
            fill="#1e293b"
            opacity="0.5"
          />
          <path
            d="M 780 540 Q 850 560 810 620 Q 770 580 780 540"
            fill="#0f172a"
            opacity="0.65"
          />
          <path
            d="M 770 560 Q 820 575 785 615 Q 755 575 770 560"
            fill="#1e293b"
            opacity="0.5"
          />

          {/* Head/face outline */}
          <ellipse
            cx="500"
            cy="540"
            rx="175"
            ry="130"
            fill="#0b1120"
          />

          {/* Mouth open cavity */}
          <g id="mouth">
            <ellipse
              cx="500"
              cy="545"
              rx="95"
              ry="42"
              fill="#02040a"
            />
            <ellipse
              cx="500"
              cy="545"
              rx="95"
              ry="42"
              fill="url(#mouthGlow)"
            />
            <path
              d="M 410 545 Q 500 520 590 545"
            />
            <ellipse cx="500" cy="545" rx="90" ry="38" fill="none" stroke="#334155" strokeWidth="2" />
          </g>

          {/* Lower jaw hint */}
          <path
            d="M 405 588 Q 500 605 595 588"
            fill="none"
            stroke="#1e293b"
            strokeWidth="3"
            strokeLinecap="round"
          />

          {/* Nostrils */}
          <circle cx="462" cy="515" r="3" fill="#1e293b" opacity="0.6" />
          <circle cx="538" cy="515" r="3" fill="#1e293b" opacity="0.6" />

          {/* Left eye */}
          <g>
            <ellipse cx="400" cy="500" rx="26" ry="20" fill="#111827" />
            <ellipse cx="400" cy="500" rx="18" ry="14" fill="url(#eyeIris)" />
            <circle cx="397" cy="497" r="7" fill="#020617" />
            <circle cx="403" cy="493" r="4" fill="#ffffff" opacity="0.9" />
            <circle cx="403" cy="493" r="1.5" fill="#ffffff" opacity="0.6" />
          </g>

          {/* Right eye */}
          <g>
            <ellipse cx="600" cy="500" rx="26" ry="20" fill="#111827" />
            <ellipse cx="600" cy="500" rx="18" ry="14" fill="url(#eyeIris)" />
            <circle cx="603" cy="497" r="7" fill="#020617" />
            <circle cx="607" cy="493" r="4" fill="#ffffff" opacity="0.9" />
            <circle cx="607" cy="493" r="1.5" fill="#ffffff" opacity="0.6" />
          </g>

          {/* Cheek/scale accent */}
          <ellipse cx="345" cy="560" rx="40" ry="28" fill="#1e293b" opacity="0.35" />
          <ellipse cx="655" cy="560" rx="40" ry="28" fill="#1e293b" opacity="0.35" />
          <ellipse cx="500" cy="590" rx="110" ry="30" fill="#1e293b" opacity="0.3" />
        </g>

        <style>{`
          @keyframes bubbleRise {
            0% { transform: translateY(0) translateX(0); opacity: var(--b-opacity, 0.4); }
            50% { transform: translateY(-40px) translateX(var(--b-sway, 12px)); opacity: var(--b-opacity, 0.4); }
            100% { transform: translateY(-110vh) translateX(0); opacity: 0; }
          }
          @keyframes particleDrift {
            0% { transform: translate(0, 0); opacity: var(--p-opacity, 0.45); }
            100% { transform: translate(14px, -10px); opacity: var(--p-opacity, 0.45); }
          }
          @media (prefers-reduced-motion: reduce) {
            circle { animation: none !important; }
          }
        `}</style>
      </svg>

      {/* Bubble/particle opacity + sway via inline style attributes is handled above via style prop. */}
    </div>
  );
}
