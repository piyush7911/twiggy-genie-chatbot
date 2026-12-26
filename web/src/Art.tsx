import { useId } from "react";

export function Genie({ small = false }: { small?: boolean }) {
  const id = useId();
  return (
    <svg
      className={small ? "genie small" : "genie"}
      aria-hidden
      viewBox={small ? "30 10 116 118" : "0 0 182 142"}
      fill="none"
    >
      <defs>
        <radialGradient id={id + "body"} cx=".33" cy=".3" r=".78">
          <stop stopColor="#ffbc4b" />
          <stop offset=".55" stopColor="#ff822e" />
          <stop offset="1" stopColor="#f5490d" />
        </radialGradient>
        <linearGradient id={id + "shine"} x2=".4" y2="1">
          <stop stopColor="#fff7c6" />
          <stop offset="1" stopColor="#ffd692" stopOpacity=".05" />
        </linearGradient>
      </defs>
      {!small && (
        <>
          <ellipse
            cx="88"
            cy="133"
            rx="33"
            ry="3.5"
            fill="#f2d7bf"
            opacity=".6"
          />
          <path
            d="M25 43Q26 30 38 29Q26 27 25 15Q23 27 12 29Q23 30 25 43M154 76Q155 65 166 64Q155 62 154 52Q152 62 143 64Q152 65 154 76"
            fill="#ffab20"
          />
          <path
            d="M150 40Q151 27 163 25Q151 23 150 11Q148 23 137 25Q148 27 150 40M23 91Q24 84 31 83Q24 82 23 75Q22 82 15 83Q22 84 23 91"
            fill="#ff6728"
          />
          <circle cx="45" cy="12" r="2.8" fill="#ff9448" />
          <circle cx="169" cy="43" r="2.1" fill="#ffc436" />
        </>
      )}
      <g className="bob">
        <path
          d="M92 110C58 112 36 97 36 71C36 50 49 35 70 29C80 26 89 21 89 11C89 7 95 9 99 11Q113 17 111 31C138 38 146 59 139 79C134 96 118 108 128 114Q131 116 136 115C142 113 141 119 133 122C117 129 99 124 92 110Z"
          fill={"url(#" + id + "body)"}
        />
        <path
          d="M46 58Q51 39 73 35Q94 30 94 16Q101 31 80 39Q57 46 53 60Q48 67 46 58"
          fill={"url(#" + id + "shine)"}
        />
        <g
          stroke="#3f2319"
          strokeWidth="6.7"
          strokeLinecap="round"
          className="blink"
        >
          <path d="M68 64v7m41-7v7" />
        </g>
        <g fill="#ff5231">
          <ellipse cx="59" cy="79" rx="7.7" ry="4.5" />
          <ellipse cx="118" cy="79" rx="7.7" ry="4.5" />
        </g>
        <path
          d="M81 76Q88 86 96 76"
          stroke="#482118"
          strokeWidth="4.2"
          strokeLinecap="round"
        />
      </g>
    </svg>
  );
}

type Kind = "spice" | "fresh" | "sweet" | "quick";
export function Food({ kind }: { kind: Kind }) {
  const id = useId();
  const url = (s: string) => "url(#" + id + s + ")";
  return (
    <svg viewBox="0 0 112 90" aria-hidden className="food" fill="none">
      <defs>
        {[
          ["b", "#fffef5", "#d4bbb3"],
          ["r", "#ff7149", "#bb2511"],
          ["g", "#c2eb5a", "#358139"],
          ["d", "#ffe093", "#ec921a"],
          ["s", "#ee9543", "#842c19"],
        ].map(([key, a, b]) => (
          <radialGradient key={key} id={id + key} cx=".32" cy=".17" r=".86">
            <stop stopColor={a} />
            <stop offset="1" stopColor={b} />
          </radialGradient>
        ))}
      </defs>
      <ellipse cx="56" cy="77" rx="36" ry="5" fill="#7e421d" opacity=".12" />
      {kind === "spice" ? (
        <g transform="rotate(-10 56 45)">
          <path
            d="M13 55C43 68 50 46 62 26S101 26 89 48C74 77 37 85 12 58Q10 54 13 55"
            fill={url("r")}
          />
          <path
            d="M58 28Q68 15 79 20Q85 9 99 13"
            stroke="#368343"
            strokeWidth="6"
            strokeLinecap="round"
          />
          <path
            d="M57 29Q68 11 86 21L95 34L80 30L78 40Q74 23 57 29"
            fill={url("g")}
          />
          <path
            d="M47 59Q57 54 64 40"
            stroke="#ffad80"
            strokeWidth="5"
            strokeLinecap="round"
          />
          <path
            d="M29 42L24 36M39 34L38 24M48 34L51 29"
            stroke="#f8792e"
            strokeWidth="3"
            strokeLinecap="round"
          />
        </g>
      ) : kind === "quick" ? (
        <g transform="rotate(-14 56 45)">
          <path
            d="M22 48Q20 14 57 13Q92 13 92 48L90 56Q84 76 57 76Q27 76 22 55Z"
            fill={url("d")}
          />
          <circle cx="57" cy="44" r="27" fill="#fff8de" />
          <path
            d="M43 12L36 6M72 12L81 6M57 4V12"
            stroke="#805038"
            strokeWidth="5"
            strokeLinecap="round"
          />
          <path
            d="M23 15Q34 -1 44 6L25 25Q21 23 23 15M68 6Q82 -1 93 15Q94 23 90 24Z"
            fill={url("r")}
          />
          <path
            d="M57 25V44L70 52"
            stroke="#914733"
            strokeWidth="4"
            strokeLinecap="round"
          />
          <circle cx="57" cy="44" r="4" fill="#fd683c" />
          <path
            d="M30 72L27 77M82 72L85 77"
            stroke="#90513a"
            strokeWidth="5"
            strokeLinecap="round"
          />
        </g>
      ) : (
        <>
          <ellipse cx="56" cy="43" rx="42" ry="12" fill="#ac6841" />
          {kind === "fresh" ? (
            <>
              {[25, 47, 72, 88, 58, 34, 75].map((x, i) => (
                <g
                  key={i}
                  transform={
                    "translate(" +
                    x +
                    " " +
                    [32, 26, 23, 32, 40, 43, 44][i] +
                    ") rotate(" +
                    [-44, -23, 26, 40, 18, -70, 63][i] +
                    ")"
                  }
                >
                  <path
                    d="M0 21Q-20 3 -11 -6Q-14 -19 -3 -15Q10 -24 10 -9Q20 -5 0 21"
                    fill={url("g")}
                  />
                  <path d="M0 16L-2 -8" stroke="#edf6a3" strokeWidth="2" />
                </g>
              ))}
              <circle cx="39" cy="33" r="10" fill={url("r")} />
              <circle cx="77" cy="42" r="9" fill={url("r")} />
              <circle
                cx="56"
                cy="40"
                r="11"
                fill="#d1ee69"
                stroke="#529441"
                strokeWidth="4"
              />
              <path
                d="M56 36L55 44M51 39L60 41"
                stroke="white"
                strokeWidth="2"
              />
            </>
          ) : (
            <>
              {[
                [52, 26],
                [72, 27],
                [33, 40],
                [78, 46],
                [55, 45],
              ].map(([x, y], i) => (
                <g key={i}>
                  <circle cx={x} cy={y} r="16" fill={url("s")} />
                  <path
                    d={"M" + (x - 10) + " " + (y - 6) + "q2 -5 8 -6"}
                    stroke="#ffd08a"
                    strokeWidth="3"
                    strokeLinecap="round"
                  />
                  <path
                    d={"M" + x + " " + (y - 12) + "l6 4m-8 2l4 -3"}
                    stroke="#d4de68"
                    strokeWidth="2.6"
                    strokeLinecap="round"
                  />
                </g>
              ))}
            </>
          )}
          <path
            d="M14 43Q57 62 98 43Q96 70 68 76Q56 79 44 76Q18 70 14 43"
            fill={url("b")}
          />
          <path
            d="M15 43Q56 61 97 43"
            stroke="white"
            strokeLinecap="round"
            strokeWidth="4"
          />
        </>
      )}
    </svg>
  );
}
