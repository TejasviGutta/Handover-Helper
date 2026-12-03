import { createContext, createElement, useContext, useEffect, useState } from "react";
import { supabase } from "./supabaseClient.js";

// Escape % and _ so an email is matched exactly by ilike.
const escapeLike = (value) => value.replace(/[\\%_]/g, "\\$&");
const emptyRole = { user: null, role: null, isDeparting: false };
const RoleContext = createContext(null);

// Looks up the signed-in user, their role, and whether they are the
// departing employee on any handover.
// status: "loading" | "signed-out" | "ready"
export function RoleProvider({ children }) {
  const [state, setState] = useState({ ...emptyRole, status: "loading" });

  useEffect(() => {
    let revision = 0;
    let accountId;
    let timer;

    async function load(userId, currentRevision) {
      const { data } = await supabase.auth.getUser();
      const user = data?.user ?? null;
      if (revision !== currentRevision) return;
      if (user?.id !== userId) {
        setState({ ...emptyRole, status: "signed-out" });
        return;
      }

      const { data: profile } = await supabase
        .from("profiles")
        .select("role, email, full_name")
        .eq("id", user.id)
        .maybeSingle();

      const role = profile?.role ?? null;

      // Departing employee check: does their email (or name) appear as
      // `departing_employee` on any handover? If RLS hides the rows, this
      // simply returns nothing and access stays closed.
      let isDeparting = false;
      const names = [profile?.email ?? user.email, profile?.full_name].filter(
        Boolean,
      );
      for (const name of names) {
        const { data: rows } = await supabase
          .from("handovers")
          .select("id")
          .ilike("departing_employee", escapeLike(name.trim()))
          .limit(1);
        if (rows && rows.length > 0) {
          isDeparting = true;
          break;
        }
      }

      if (revision === currentRevision) setState({ status: "ready", user, role, isDeparting });
    }

    const { data: { subscription } } = supabase.auth.onAuthStateChange((_event, session) => {
      const nextId = session?.user?.id ?? null;
      if (nextId === accountId) return;
      accountId = nextId;
      const currentRevision = ++revision;
      clearTimeout(timer);
      setState({ ...emptyRole, status: nextId ? "loading" : "signed-out" });
      if (nextId) {
        // Supabase calls run after the auth callback releases its lock.
        timer = setTimeout(() => {
          load(nextId, currentRevision).catch(() => {
            if (revision === currentRevision) setState({ ...emptyRole, status: "signed-out" });
          });
        }, 0);
      }
    });

    return () => {
      revision += 1;
      clearTimeout(timer);
      subscription.unsubscribe();
    };
  }, []);

  return createElement(RoleContext.Provider, { value: state }, children);
}

export function useRole() {
  return useContext(RoleContext);
}
