export type FileRow<T> =
  | { kind: 'dir'; key: string; path: string; name: string; depth: number; count: number }
  | { kind: 'file'; key: string; name: string; depth: number; entry: T };

interface DirNode<T> {
  path: string;
  dirs: Map<string, DirNode<T>>;
  files: { name: string; entry: T }[];
  count: number;
}

/** Flat view: one row per file labelled with its full relative path. */
export function listRows<T extends { rel_path: string }>(entries: T[]): FileRow<T>[] {
  return entries.map((entry) => ({ kind: 'file', key: `f:${entry.rel_path}`, name: entry.rel_path, depth: 0, entry }));
}

/** Tree view: folders first, then files, keeping the incoming order and skipping children of collapsed folders. */
export function treeRows<T extends { rel_path: string }>(
  entries: T[],
  collapsed: Record<string, boolean>,
): FileRow<T>[] {
  const root: DirNode<T> = { path: '', dirs: new Map(), files: [], count: 0 };
  for (const entry of entries) {
    const parts = entry.rel_path.split('/');
    const name = parts.pop() ?? entry.rel_path;
    let node = root;
    for (const part of parts) {
      let child = node.dirs.get(part);
      if (!child) {
        child = { path: node.path ? `${node.path}/${part}` : part, dirs: new Map(), files: [], count: 0 };
        node.dirs.set(part, child);
      }
      child.count += 1;
      node = child;
    }
    node.files.push({ name, entry });
  }

  const rows: FileRow<T>[] = [];
  const walk = (node: DirNode<T>, depth: number) => {
    for (const [name, child] of node.dirs) {
      rows.push({ kind: 'dir', key: `d:${child.path}`, path: child.path, name, depth, count: child.count });
      if (!collapsed[child.path]) walk(child, depth + 1);
    }
    for (const f of node.files) {
      rows.push({ kind: 'file', key: `f:${f.entry.rel_path}`, name: f.name, depth, entry: f.entry });
    }
  };
  walk(root, 0);
  return rows;
}
