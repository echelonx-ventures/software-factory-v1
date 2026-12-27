"use client";

import { useEffect, useState } from "react";
import { FormError, inputClass } from "@/components/AuthCard";
import { changePlan, errorMessage, getPlans, listOrganizations, type AdminOrganization, type Plan } from "@/lib/api";

export default function AdminOrganizationsPage() {
  const [search, setSearch] = useState("");
  const [organizations, setOrganizations] = useState<AdminOrganization[]>([]);
  const [plans, setPlans] = useState<Plan[]>([]);
  const [error, setError] = useState("");

  useEffect(() => {
    getPlans().then(setPlans).catch((err) => setError(errorMessage(err)));
  }, []);

  useEffect(() => {
    let current = true;
    const timer = setTimeout(() => {
      listOrganizations(search)
        .then((found) => current && setOrganizations(found))
        .catch((err) => current && setError(errorMessage(err)));
    }, 250);
    return () => {
      current = false;
      clearTimeout(timer);
    };
  }, [search]);

  const handlePlan = async (org: AdminOrganization, plan: string) => {
    setError("");
    try {
      await changePlan(org.id, plan);
      setOrganizations((list) => list.map((o) => (o.id === org.id ? { ...o, plan } : o)));
    } catch (err) {
      setError(errorMessage(err));
    }
  };

  return (
    <div className="space-y-4">
      <input
        aria-label="Search organizations"
        placeholder="Search by name or owner's email"
        value={search}
        onChange={(e) => setSearch(e.target.value)}
        className={inputClass}
      />
      {error && <FormError>{error}</FormError>}
      <div className="overflow-x-auto">
        <table className="w-full text-sm text-left">
          <thead className="text-zinc-500">
            <tr>
              <th className="py-2 pr-4 font-medium">Organization</th>
              <th className="py-2 pr-4 font-medium">Owner</th>
              <th className="py-2 pr-4 font-medium">Builds this month</th>
              <th className="py-2 font-medium">Plan</th>
            </tr>
          </thead>
          <tbody>
            {organizations.map((org) => (
              <tr key={org.id} className="border-t border-zinc-800 text-zinc-300">
                <td className="py-3 pr-4 text-white">{org.name}</td>
                <td className="py-3 pr-4">{org.owner_email ?? "–"}</td>
                <td className="py-3 pr-4">{org.builds_this_month}</td>
                <td className="py-3">
                  <select
                    aria-label={`Plan of ${org.name}`}
                    value={org.plan}
                    onChange={(e) => handlePlan(org, e.target.value)}
                    className="px-3 py-1.5 rounded-lg bg-zinc-900 border border-zinc-700"
                  >
                    {plans.map((plan) => (
                      <option key={plan.code} value={plan.code}>
                        {plan.name}
                      </option>
                    ))}
                  </select>
                </td>
              </tr>
            ))}
          </tbody>
        </table>
        {organizations.length === 0 && <p className="py-6 text-zinc-500">No organizations found.</p>}
      </div>
    </div>
  );
}
