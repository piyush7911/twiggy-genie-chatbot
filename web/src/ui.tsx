import { motion, useIsPresent } from "motion/react";
import { useLayoutEffect, useRef, type ReactNode } from "react";
import { X, Star, Clock3, BookmarkCheck } from "lucide-react";
import { money, label, type Cart, type Dish } from "./api";

export function Modal({
  title,
  close,
  children,
  busy,
}: {
  title: string;
  close: () => void;
  children: ReactNode;
  busy: boolean;
}) {
  const present = useIsPresent();
  const ref = useRef<HTMLDialogElement>(null);
  useLayoutEffect(() => {
    const d = ref.current!;
    d.showModal();
    return () => d.close();
  }, []);
  return (
    <motion.dialog
      initial={{ opacity: 0, y: 12, scale: 0.98 }}
      animate={{ opacity: 1, y: 0, scale: 1 }}
      exit={{ opacity: 0, y: 6, scale: 0.99 }}
      transition={{ duration: present ? 0.24 : 0.16, ease: [0.22, 1, 0.36, 1] }}
      data-closing={!present}
      aria-busy={busy}
      aria-label={title}
      ref={ref}
      onCancel={(e) => {
        e.preventDefault();
        close();
      }}
      onClick={(e) => {
        if (e.target === e.currentTarget) close();
      }}
    >
      <div className="dialogInner">
        <div className="row spread modalTitle">
          <h2>{title}</h2>
          <button className="icon" aria-label="Close" onClick={close}>
            <X />
          </button>
        </div>
        {children}
      </div>
    </motion.dialog>
  );
}
export function DishCard({
  item: d,
  children,
  best,
}: {
  item: Dish;
  children?: ReactNode;
  best?: boolean;
}) {
  const showBadges = best || !!d.memory_tag;
  return (
    <article
      className={
        "dish" +
        (best ? " dishBest" : "") +
        (d.memory_tag ? " dishMemory" : "")
      }
    >
      {showBadges && (
        <div className="cardBadges">
          {best && <span className="cardBadge badgeBest">Best match</span>}
          {d.memory_tag && (
            <span className="cardBadge badgeMemory">
              <BookmarkCheck size={11} />
              {d.memory_tag}
            </span>
          )}
        </div>
      )}
      <div className="dishTop">
        <div className="dishTitleRow">
          <strong>{d.name}</strong>
          <span className="idTag">{d.id}</span>
        </div>
        <b>{money(d.amount_paise ?? d.unit_paise)}</b>
      </div>
      {d.restaurant && <div className="dishStore">{d.restaurant}</div>}
      <div className="row wrap facts">
        <span className={d.veg_type === "veg" ? "veg" : ""}>
          {d.veg_type === "veg"
            ? "Veg"
            : d.veg_type === "egg"
              ? "Egg"
              : "Non-veg"}
          {d.jain_friendly ? " · Jain" : ""}
        </span>
        <span>
          <Star size={12} fill="#f7b52e" color="#f7b52e" />
          {d.rating}
        </span>
        <span>
          <Clock3 size={12} />
          {d.eta_minutes}m
        </span>
        <span>Spice {d.spice_level}/5</span>
      </div>
      <small className="allergenLine">
        Allergens: {d.allergens.map(label).join(", ") || "None"}
      </small>
      {(d.requested_quantity ?? 1) > 1 && (
        <small>
          {d.requested_quantity} × {money(d.unit_paise)}
        </small>
      )}
      {children}
    </article>
  );
}
export function Summary({ cart: c }: { cart: Cart }) {
  return (
    <section className="stack receipt">
      <strong>{c.restaurant?.name}</strong>
      {c.lines.map((l) => (
        <div className="row spread receiptLine" key={l.id}>
          <span>
            {l.quantity} × {l.name}{" "}
            <small className="unitNote">({money(l.unit_paise)})</small>
          </span>
          <b>{money(l.amount_paise!)}</b>
        </div>
      ))}
      <hr />
      <div className="row spread">
        <b>Total</b>
        <b>{money(c.total_paise)}</b>
      </div>
      {c.quantity > 0 && (
        <small>
          {c.destination} ·{" "}
          {c.approximate ? "Approximate ETA · " : "ETA "}
          {c.eta_minutes} min
        </small>
      )}
    </section>
  );
}
export function LoadingRows({ label }: { label: string }) {
  return (
    <div className="loadingRows" role="status">
      <small>{label}</small>
      <i />
      <i />
      <i />
    </div>
  );
}
