"""Read VPX compound files without recursing over their directory trees."""

import olefile


class VpxOleFile(olefile.OleFileIO):
    def loaddirectory(self, sect):
        # Match olefile 0.47's directory loading and defect handling, but keep
        # the sibling and storage traversal on an explicit stack.
        self.directory_fp = self._open(sect, force_FAT=True)
        self.direntries = [None] * (self.directory_fp.size // 128)
        self.root = self._load_direntry(0)
        pending = [("storage", self.root, None)]
        while pending:
            action, parent, entry = pending.pop()
            if action == "storage":
                if parent.sid_child != olefile.NOSTREAM:
                    pending.append(("sort", parent, None))
                    pending.append(("visit", parent, parent.sid_child))
            elif action == "sort":
                parent.kids.sort()
            elif action == "append":
                name = entry.name.lower()
                if name in parent.kids_dict:
                    self._raise_defect(olefile.DEFECT_INCORRECT, "Duplicate filename in OLE storage")
                parent.kids.append(entry)
                parent.kids_dict[name] = entry
            elif entry != olefile.NOSTREAM:
                if entry < 0 or entry >= len(self.direntries):
                    self._raise_defect(olefile.DEFECT_INCORRECT, "OLE DirEntry index out of range")
                    continue
                child = self._load_direntry(entry)
                if child.used:
                    self._raise_defect(olefile.DEFECT_INCORRECT, "OLE Entry referenced more than once")
                    continue
                child.used = True
                pending.append(("storage", child, None))
                pending.append(("visit", parent, child.sid_right))
                pending.append(("append", parent, child))
                pending.append(("visit", parent, child.sid_left))

    def _list(self, files, prefix, node, streams=True, storages=False):
        path = prefix + [node.name]
        pending = [iter(node.kids)]
        while pending:
            entry = next(pending[-1], None)
            if entry is None:
                pending.pop()
                path.pop()
            elif entry.entry_type == olefile.STGTY_STORAGE:
                if storages:
                    files.append(path[1:] + [entry.name])
                path.append(entry.name)
                pending.append(iter(entry.kids))
            elif entry.entry_type == olefile.STGTY_STREAM:
                if streams:
                    files.append(path[1:] + [entry.name])
            else:
                self._raise_defect(
                    olefile.DEFECT_INCORRECT,
                    "The directory tree contains an entry which is not a stream nor a storage.")
