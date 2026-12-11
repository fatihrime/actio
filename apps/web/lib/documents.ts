// The documents of whoever has the session, as the API last listed them: how many their
// plan lets them keep at once, the largest file taken, and the documents themselves
// (ADR 0061).
//
// Read once with the session, and held under it, as the models and the usage are. The
// page reads them again while a file attached to a question is being read, a look every
// second (`look`), and the newest look is what is held.
import { useCallback } from "react";
import useSWR from "swr";

import { listDocuments } from "@/lib/api/client";
import type { DocumentList } from "@/lib/api/client";

export interface Documents {
  /** What the API last said. Nothing until it has. */
  read: DocumentList | null;
  /** Read them again, now: the list as a read that begins now says it, which is held
   * from then on. Throws what the reading was refused with, or a `TypeError` where it
   * got no answer. A list that is as it was changes nothing that is held, and draws
   * nothing again. */
  look: () => Promise<DocumentList>;
}

/** The documents of whoever has the session. `holder` is what the session's data is
 * held under (`Session.holder`): nothing read for one session is shown in the next.
 * Nothing is read while there is no session. */
export function useDocuments(holder: string | null): Documents {
  const { data, mutate } = useSWR<DocumentList, unknown>(
    holder === null ? null : (["documents", holder] as const),
    listDocuments,
    // Until they are read, nothing can be attached: they are read again whenever the
    // window is returned to, which is retry enough.
    { shouldRetryOnError: false },
  );
  // A look is a reading of its own, and never SWR's: SWR hands a caller that asks it to
  // read again whatever it holds once that reading is over, the list from before when
  // the reading failed, and a list read before a file's upload was answered doesn't
  // have the file. Whoever looks has to know that what it is given was read after.
  const look = useCallback(async () => {
    const list = await listDocuments();
    await mutate(list, { revalidate: false });
    return list;
  }, [mutate]);
  return { read: data ?? null, look };
}
