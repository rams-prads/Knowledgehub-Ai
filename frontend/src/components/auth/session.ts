import { createContext, useContext } from "react";

import type { UserRecord } from "../../types/api";

export interface SessionValue {
  /** Whether the server asks people to sign in at all. */
  authEnabled: boolean;
  /** The signed-in person, or null when login is off. */
  user: UserRecord | null;
  /** May upload, rename, re-index and delete documents. */
  canManage: boolean;
  signOut: () => Promise<void>;
}

export const SessionContext = createContext<SessionValue>({
  authEnabled: false,
  user: null,
  canManage: true,
  signOut: async () => {},
});

export function useSession(): SessionValue {
  return useContext(SessionContext);
}
