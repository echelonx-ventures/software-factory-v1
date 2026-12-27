"use client";

import { useEffect, useState } from "react";
import { inputClass } from "@/components/AuthCard";
import { getPlaces, type Places } from "@/lib/api";

export function usePlaces(): Places | null {
  const [places, setPlaces] = useState<Places | null>(null);
  useEffect(() => {
    getPlaces().then(setPlaces).catch((error) => console.error("Could not load the countries", error));
  }, []);
  return places;
}

interface Props {
  places: Places;
  country: string;
  region: string;
  /** Offers "any country" and "any region", for tax rules. */
  allowAny?: boolean;
  onChange: (place: { country: string; region: string }) => void;
}

export default function PlaceFields({ places, country, region, allowAny, onChange }: Props) {
  const regions = places.regions[country];
  return (
    <>
      <label className="block text-sm text-zinc-300 space-y-1.5">
        <span>Country</span>
        <select
          required={!allowAny}
          value={country}
          onChange={(e) => onChange({ country: e.target.value, region: "" })}
          className={inputClass}
        >
          <option value="">{allowAny ? "All other countries" : "Choose..."}</option>
          {places.countries.map((c) => (
            <option key={c.code} value={c.code}>
              {c.name}
            </option>
          ))}
        </select>
      </label>
      {(country || !allowAny) && (
        <label className="block text-sm text-zinc-300 space-y-1.5">
          <span>{regions ? "State" : allowAny ? "State or region (empty for all)" : "State or region (optional)"}</span>
          {regions ? (
            <select
              required={!allowAny}
              value={region}
              onChange={(e) => onChange({ country, region: e.target.value })}
              className={inputClass}
            >
              <option value="">{allowAny ? "All other states" : "Choose..."}</option>
              {regions.map((r) => (
                <option key={r.code} value={r.code}>
                  {r.name} ({r.code})
                </option>
              ))}
            </select>
          ) : (
            <input
              maxLength={80}
              value={region}
              onChange={(e) => onChange({ country, region: e.target.value })}
              className={inputClass}
            />
          )}
        </label>
      )}
    </>
  );
}
