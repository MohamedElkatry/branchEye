import { useCallback, useEffect, useState } from "react";
import { messageOf } from "../auth/api";
import { Button, Card } from "./kit";

// What a page needs from the API, loaded when it opens. load must be the same function on every render.
export function useLoaded(load) {
  const [data, setData] = useState(null); // null until loaded
  const [failure, setFailure] = useState("");

  const reload = useCallback(() => {
    setFailure("");
    load().then(setData, (error) => setFailure(messageOf(error)));
  }, [load]);

  useEffect(reload, [reload]);

  return { data, setData, failure, reload };
}

// Stands in for the page until its data is there. what: "products".
export function LoadingCard({ what, failure, onRetry }) {
  return (
    <Card>
      {failure ? (
        <div role="alert" className="flex flex-col items-center gap-4 py-10 text-center text-sm text-subtle">
          <p>{failure}</p>
          <Button onClick={onRetry}>Try Again</Button>
        </div>
      ) : (
        <p role="status" className="py-10 text-center text-sm text-muted">
          Loading {what}...
        </p>
      )}
    </Card>
  );
}

// The list with an entry that was just added or edited, by name like the API's.
export const withItem = (items, item) => [...items.filter((other) => other.id !== item.id), item].sort((a, b) => a.name.localeCompare(b.name));
