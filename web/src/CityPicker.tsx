import { useState } from "react";
import { Check, MapPin } from "lucide-react";
import { cities } from "./api";

const landmarks: Record<string, string> = {
  Bengaluru:
    "M7 41V23H21V17H43V23H57V41 M4 26H60 M20 21H44 M24 17Q24 11 32 8Q40 11 40 17Z M32 8V4 M9 23Q12 13 16 23 M48 23Q52 13 55 23 M12 31V37 M17 31V37 M23 29V41 M28 29V41 M36 29V41 M41 29V41 M47 31V37 M52 31V37 M19 37H45 M17 41H47",
  Mumbai:
    "M9 41V18H18V13H46V18H55V41 M8 23H56 M20 41V19H44V41 M25 41V31Q25 26 32 23Q39 26 39 31V41 M12 18V13Q14 6 16 13V18 M48 18V13Q50 6 52 13V18 M24 13V9H40V13 M13 30V35 M51 30V35 M24 16H40",
  Delhi:
    "M14 41V36H17V18H15V14H21V9H26V6H38V9H43V14H49V18H47V36H50V41 M15 18H49 M21 14H43 M25 41V30A7 7 0 0 1 39 30V41 M17 33H25 M39 33H47 M21 23V27 M43 23V27 M29 11H35",
  Hyderabad:
    "M14 41V14H20V41 M44 41V14H50V41 M13 14H21L17 6Z M43 14H51L47 6Z M12 19H22 M42 19H52 M20 23H44 M20 17H44 M24 41V34Q24 29 32 26Q40 29 40 34V41 M24 17V13 M32 17V10 M40 17V13 M13 30H21 M43 30H51",
  Pune: "M6 41V27H18V21H23V15L32 9L41 15V21H46V27H58V41 M5 31H18 M46 31H59 M18 41V25H46V41 M21 16H43 M26 41V34Q26 30 32 28Q38 30 38 34V41 M28 20H36 M32 9V3L39 5L32 7 M10 35H13 M51 35H54",
  Chennai:
    "M16 41V35H19V29H22V23H25V17H28V11H36V17H39V23H42V29H45V35H48V41 M14 35H50 M17 29H47 M20 23H44 M23 17H41 M26 11H38 M29 8V6 M35 8V6 M32 8V4 M29 41V38H35V41 M26 26H28 M36 26H38 M31 20H33 M10 41V34 M6 35Q10 28 14 35 M54 41V34 M50 35Q54 28 58 35",
};
export function CityPicker({
  current,
  busy,
  hasAddress,
  save,
}: {
  current: string;
  busy: boolean;
  hasAddress: boolean;
  save: (city: string) => void;
}) {
  const [selected, select] = useState(current);
  const changed = selected !== current;
  return (
    <div className="stack cityPicker">
      <p>Choose a city to see nearby restaurants and delivery times.</p>
      <div className="cityGrid">
        {cities.map((city) => (
          <button
            key={city}
            disabled={busy}
            aria-pressed={selected === city}
            onClick={() => select(city)}
          >
            <svg
              aria-hidden
              width="64"
              height="46"
              viewBox="0 0 64 46"
              fill="none"
              stroke="currentColor"
              strokeWidth="1.6"
              strokeLinejoin="round"
              strokeLinecap="round"
            >
              <circle
                cx="32"
                cy="25"
                r="20"
                fill="currentColor"
                opacity=".08"
                stroke="none"
              />
              <path d={landmarks[city]} />
              <path d="M4 41H60" />
            </svg>
            {city}
            {selected === city && (
              <Check size={16} strokeWidth={3} aria-hidden />
            )}
          </button>
        ))}
      </div>
      <small aria-live="polite">
        {changed && hasAddress
          ? "Changing city clears your saved delivery label and location."
          : "Estimates use the city centre unless you’ve saved a delivery point."}
      </small>
      <button
        className="primary"
        disabled={busy}
        onClick={() => save(selected)}
      >
        <MapPin size={17} />
        {busy
          ? "Updating…"
          : changed
            ? "Switch to " + selected
            : "Keep " + current}
      </button>
    </div>
  );
}
