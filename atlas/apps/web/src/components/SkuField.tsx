import { useState } from "react";

import { useApi, useKept } from "../hooks/useApi";
import { Field } from "./ui";

export interface Named {
  id: number;
  code: string;
  name: string;
}

const SKU_LIMIT = 500; // the list the browser shows at once; larger workspaces search

/** The SKUs to choose from, with a search in workspaces that have more than one list can show. */
export function useSkuList() {
  const [search, setSearch] = useState("");
  const [large, setLarge] = useState(false); // stays true while a search shows fewer
  const api = useApi<{ items: Named[]; total: number }>("/skus", { limit: SKU_LIMIT, q: search || undefined });
  const kept = useKept(api.data);
  if (!large && (api.data?.total ?? 0) > SKU_LIMIT) setLarge(true);
  return { ...api, items: kept?.items ?? null, none: api.data?.items.length === 0 && !search, large, search, setSearch };
}

interface SkuFieldProps {
  list: ReturnType<typeof useSkuList>;
  /** The first option, for a form in which no SKU means every SKU. */
  all?: string;
}

/** A form field named "sku". */
export function SkuField({ list, all }: SkuFieldProps) {
  return (
    <>
      {list.large ? (
        <Field label="Find a SKU">
          <input className="input" type="search" value={list.search} onChange={(event) => list.setSearch(event.target.value)} />
        </Field>
      ) : null}
      <Field label="SKU">
        <select className="input" name="sku" required={all === undefined}>
          {all === undefined ? null : <option value="">{all}</option>}
          {list.items?.map((item) => (
            <option key={item.id} value={item.id}>
              {item.code} · {item.name}
            </option>
          ))}
        </select>
      </Field>
    </>
  );
}
