"use client";

import { useState } from "react";
import { useAuth } from "@/lib/auth";
import Navbar from "@/components/Navbar";
import { Check, Loader2, User, Bell, Shield } from "lucide-react";

export default function SettingsPage() {
  const { user } = useAuth();
  const [name, setName] = useState(user?.full_name || "");
  const [email] = useState(user?.email || "");
  const [saving, setSaving] = useState(false);
  const [saved, setSaved] = useState(false);
  const [notifications, setNotifications] = useState(true);
  const [darkMode] = useState(true);

  const handleSave = async () => {
    setSaving(true);
    // API call to update user profile would go here
    await new Promise((r) => setTimeout(r, 500));
    setSaving(false);
    setSaved(true);
    setTimeout(() => setSaved(false), 2000);
  };

  return (
    <div className="min-h-screen">
      <Navbar />

      <main className="max-w-3xl mx-auto px-4 sm:px-6 lg:px-8 py-8 space-y-8">
        <div>
          <h1 className="text-2xl font-bold text-white">Settings</h1>
          <p className="text-zinc-400 text-sm mt-1">
            Manage your account preferences
          </p>
        </div>

        {/* Profile section */}
        <div className="p-6 rounded-xl border border-zinc-800 bg-zinc-900/50 space-y-5">
          <div className="flex items-center gap-3">
            <User className="w-5 h-5 text-zinc-500" />
            <h2 className="text-lg font-semibold text-white">Profile</h2>
          </div>

          <div>
            <label className="block text-sm font-medium text-zinc-300 mb-1.5">
              Name
            </label>
            <input
              value={name}
              onChange={(e) => setName(e.target.value)}
              className="w-full px-4 py-3 rounded-xl bg-zinc-900 border border-zinc-800 text-white focus:outline-none focus:ring-2 focus:ring-sky-500/50 focus:border-sky-500 transition-all"
            />
          </div>

          <div>
            <label className="block text-sm font-medium text-zinc-300 mb-1.5">
              Email
            </label>
            <input
              value={email}
              disabled
              className="w-full px-4 py-3 rounded-xl bg-zinc-900/50 border border-zinc-800 text-zinc-500 cursor-not-allowed"
            />
            <p className="text-xs text-zinc-600 mt-1">
              Contact support to change your email
            </p>
          </div>

          <button
            onClick={handleSave}
            disabled={saving}
            className="flex items-center gap-2 px-6 py-2.5 rounded-xl bg-gradient-to-r from-sky-500 to-blue-600 text-white font-medium hover:from-sky-400 hover:to-blue-500 transition-all disabled:opacity-50 text-sm"
          >
            {saving ? (
              <>
                <Loader2 className="w-4 h-4 animate-spin" />
                Saving...
              </>
            ) : saved ? (
              <>
                <Check className="w-4 h-4 text-green-400" />
                <span className="text-green-400">Saved</span>
              </>
            ) : (
              "Save Changes"
            )}
          </button>
        </div>

        {/* Notifications */}
        <div className="p-6 rounded-xl border border-zinc-800 bg-zinc-900/50 space-y-4">
          <div className="flex items-center gap-3">
            <Bell className="w-5 h-5 text-zinc-500" />
            <h2 className="text-lg font-semibold text-white">Notifications</h2>
          </div>

          <label className="flex items-center justify-between cursor-pointer">
            <div>
              <p className="text-sm text-zinc-300">Build notifications</p>
              <p className="text-xs text-zinc-500">
                Get notified when builds complete or fail
              </p>
            </div>
            <button
              onClick={() => setNotifications(!notifications)}
              className={`relative w-11 h-6 rounded-full transition-colors ${
                notifications ? "bg-sky-500" : "bg-zinc-700"
              }`}
            >
              <div
                className={`absolute top-0.5 w-5 h-5 rounded-full bg-white transition-transform ${
                  notifications ? "translate-x-6" : "translate-x-0.5"
                }`}
              />
            </button>
          </label>
        </div>

        {/* Appearance */}
        <div className="p-6 rounded-xl border border-zinc-800 bg-zinc-900/50 space-y-4">
          <div className="flex items-center gap-3">
            <Shield className="w-5 h-5 text-zinc-500" />
            <h2 className="text-lg font-semibold text-white">Appearance</h2>
          </div>

          <div className="flex items-center justify-between">
            <div>
              <p className="text-sm text-zinc-300">Dark mode</p>
              <p className="text-xs text-zinc-500">
                Software Factory uses dark theme by default
              </p>
            </div>
            <span className="text-xs text-green-400 bg-green-500/10 px-2 py-1 rounded-full">
              Always On
            </span>
          </div>
        </div>
      </main>
    </div>
  );
}
