import { useState } from "react";
import { useQuery } from "@tanstack/react-query";
import { api, money, type Dish, type Cart, type Store } from "../api";
import { Summary } from "../ui";
type Member = {
  id: string;
  line?: { dish_id: string; amount: number; quantity: number };
};
type Draft = {
  id: string;
  version: number;
  frozen: boolean;
  restaurant_id: string;
  expires: string;
  members?: Member[];
  own: Member;
  total_paise: number;
  proposal?: { proposal_id: string; cart: Cart; requires_switch: boolean };
};
type Invite = { token: string; invite_id: string };
export function Groups({
  store,
  city,
  budget,
  apply,
  inviteToken,
  onInviteUsed,
}: {
  store?: Store;
  city: string;
  budget: number;
  apply: (value: object) => void;
  inviteToken?: string;
  onInviteUsed?: () => void;
}) {
  const [id, setId] = useState(
      store || inviteToken ? "" : sessionStorage.getItem("draft") || "",
    ),
    [selectedStoreId, setSelectedStoreId] = useState(store?.id || ""),
    [link, share] = useState<Invite>(),
    [frozen, freeze] = useState<Draft>(),
    [error, fail] = useState(""),
    [busy, wait] = useState(false);
  const catalog = useQuery({
    queryKey: ["groupRestaurants", city],
    enabled: !id && !store,
    queryFn: () =>
      api<{ restaurants: Store[] }>(
        "/restaurants?city=" + encodeURIComponent(city),
      ),
  });
  const storesList = catalog.data?.restaurants || [];
  const activeStore =
    store ||
    storesList.find((s) => s.id === selectedStoreId) ||
    storesList[0];
  const path = "/groups/" + id;
  const draft = useQuery({
    queryKey: ["group", id],
    enabled: !!id,
    queryFn: () => api<Draft>(path),
    refetchInterval: 6000,
  });
  const d = draft.data;
  const menu = useQuery({
    queryKey: ["groupMenu", d?.restaurant_id],
    enabled: !!d,
    queryFn: () =>
      api<{ restaurant: Store; dishes: Dish[] }>(
        "/restaurants/" + d!.restaurant_id + "/menu",
      ),
  });
  const proposal =
    d?.version === frozen?.version ? frozen?.proposal : undefined;
  const [feedback, note] = useState("");
  async function send(url: string, body?: object, method?: string) {
    wait(true);
    fail("");
    note("");
    try {
      if (url.endsWith("/invites")) share(await api<Invite>(url, body));
      else if (url.includes("/invites/")) {
        await api(url, undefined, "DELETE");
        share(undefined);
      } else {
        const out = await api<Draft>(url, body, method);
        setId(out.id);
        sessionStorage.setItem("draft", out.id);
        freeze(out);
        if (id) await draft.refetch();
      }
      note(
        url.endsWith("/contribution")
          ? "Choice saved"
          : url.includes("/invites/")
            ? "Invite revoked"
            : "Group updated",
      );
      return true;
    } catch (e) {
      fail((e as Error).message);
      return false;
    } finally {
      wait(false);
    }
  }
  return (
    <fieldset disabled={busy} className="stack">
      {!id ? (
        <>
          {activeStore && (
            <form
              className="stack"
              onSubmit={(e) => {
                e.preventDefault();
                const f = new FormData(e.currentTarget);
                send("/groups", {
                  restaurant_id: activeStore.id,
                  deadline: new Date(Date.now() + 3600000).toISOString(),
                  budget: Number(f.get("budget")),
                  per_member: Number(f.get("per")),
                });
              }}
            >
              {!store && (
                <label>
                  Restaurant
                  <select
                    value={activeStore.id}
                    onChange={(e) => setSelectedStoreId(e.target.value)}
                  >
                    {storesList.map((s) => (
                      <option key={s.id} value={s.id}>
                        {s.name} ({s.cuisine})
                      </option>
                    ))}
                  </select>
                </label>
              )}
              {store && <h3>{store.name}</h3>}
              <small>Group open for one hour · Up to six members</small>
              <div className="fields">
                <label>
                  Total budget ₹
                  <input
                    type="number"
                    name="budget"
                    defaultValue={budget}
                    max={budget}
                    min={1}
                    required
                  />
                </label>
                <label>
                  Per person ₹
                  <input
                    type="number"
                    name="per"
                    defaultValue={budget}
                    min={1}
                    max={budget}
                    required
                  />
                </label>
              </div>
              <button className="primary">Create group</button>
            </form>
          )}
          {!activeStore && (
            <p>
              Enter an invite code to join an existing group order.
            </p>
          )}
          <form
            className="stack"
            key={inviteToken || "manual"}
            onSubmit={async (e) => {
              e.preventDefault();
              if (
                await send("/groups/join", {
                  token: new FormData(e.currentTarget).get("code"),
                })
              )
                onInviteUsed?.();
            }}
          >
            <label>
              Invite code
              <input name="code" defaultValue={inviteToken || ""} required />
            </label>
            <button className="secondary">Join group</button>
          </form>
        </>
      ) : (
        <>
          {d ? (
            <>
              <h3>{menu.data?.restaurant.name || d.restaurant_id}</h3>
              <small>
                {d.frozen ? "Frozen" : "Open"} until{" "}
                {new Date(d.expires).toLocaleTimeString()} ·{" "}
                {money(d.total_paise)} total
              </small>
              {d.members && (
                <>
                  {d.members.map((m, i) => (
                    <div className="row spread" key={m.id}>
                      <span>
                        {m.id === d.own.id ? "You" : "Member " + (i + 1)} ·{" "}
                        {m.line
                          ? m.line.quantity +
                            " × " +
                            (menu.data?.dishes.find(
                              (x) => x.id === m.line?.dish_id,
                            )?.name || m.line.dish_id)
                          : "Choosing"}
                      </span>
                      {m.id !== d.own.id && !d.frozen && (
                        <button
                          onClick={() =>
                            send(
                              path +
                                "/members/" +
                                m.id +
                                "?version=" +
                                d.version,
                              undefined,
                              "DELETE",
                            )
                          }
                        >
                          Remove
                        </button>
                      )}
                    </div>
                  ))}
                  {!d.frozen && (
                    <button
                      className="secondary"
                      onClick={() => send(path + "/invites", { uses: 1 })}
                    >
                      Create single-use invite
                    </button>
                  )}
                  {link && (
                    <>
                      <label>
                        Share this code
                        <input
                          readOnly
                          value={link.token}
                          onFocus={(e) => e.target.select()}
                        />
                      </label>
                      <label>
                        Share this invite link
                        <input
                          readOnly
                          value={
                            window.location.origin + "/#invite=" + link.token
                          }
                          onFocus={(e) => e.target.select()}
                        />
                      </label>
                      <button
                        onClick={() =>
                          send(path + "/invites/" + link.invite_id)
                        }
                      >
                        Revoke invite
                      </button>
                    </>
                  )}
                </>
              )}
              {!d.frozen && (
                <form
                  className="stack"
                  key={d.version}
                  onSubmit={(e) => {
                    e.preventDefault();
                    const f = new FormData(e.currentTarget);
                    send(
                      path + "/contribution",
                      {
                        version: d.version,
                        dish_id: f.get("dish") || null,
                        quantity: Number(f.get("qty")),
                      },
                      "PUT",
                    );
                  }}
                >
                  <label>
                    Your choice
                    <select
                      name="dish"
                      defaultValue={d.own.line?.dish_id || ""}
                    >
                      <option value="">No dish</option>
                      {menu.data?.dishes.map((x) => (
                        <option key={x.id} value={x.id}>
                          {x.name} · {money(x.unit_paise)}
                        </option>
                      ))}
                    </select>
                  </label>
                  <label>
                    Quantity
                    <input
                      type="number"
                      name="qty"
                      defaultValue={d.own.line?.quantity || 1}
                      min={1}
                      max={50}
                      required
                    />
                  </label>
                  <button className="secondary">Save my choice</button>
                </form>
              )}
              {d.members && (
                <button
                  className="secondary"
                  onClick={() =>
                    send(path + (d.frozen ? "/reopen" : "/freeze"), {
                      version: d.version,
                    })
                  }
                >
                  {d.frozen ? "Reopen group" : "Freeze & review"}
                </button>
              )}
              {proposal && (
                <>
                  <Summary cart={proposal.cart} />
                  <button
                    className="primary"
                    onClick={() =>
                      apply({
                        operation: proposal.requires_switch
                          ? "replace_cart"
                          : "patch",
                        proposal_id: proposal.proposal_id,
                        acknowledge_switch: proposal.requires_switch,
                      })
                    }
                  >
                    {proposal.requires_switch
                      ? "Replace cart with group"
                      : "Apply group to cart"}
                  </button>
                </>
              )}
            </>
          ) : (
            draft.error?.message || "Opening group…"
          )}
          <button
            className="link"
            onClick={() => {
              setId("");
              sessionStorage.removeItem("draft");
              share(undefined);
              freeze(undefined);
            }}
          >
            Close draft on this device
          </button>
        </>
      )}
      {feedback && <small role="status">{feedback}</small>}
      {error && <p role="alert">{error}</p>}
    </fieldset>
  );
}
