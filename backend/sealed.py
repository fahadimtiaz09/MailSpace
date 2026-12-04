"""sealed.py — MongoDB collections that encrypt email content automatically.

`messages`, `mailboxes` and `reports` (database.py) are wrapped in SealedCollection:

* insert / update: the private fields are encrypted (crypto.seal) before they
  reach MongoDB, and the plain `search_text` is replaced by `search_tokens`
  (HMAC-SHA-256 blind index).
* find / find_one / aggregate ...: every encrypted value in the result is
  decrypted again, so the rest of the code keeps working with normal text.

Everything else (count_documents, delete_one, create_index, ...) goes straight
to the real collection. Attachment files are wrapped in SealedFiles.
"""
import crypto

# Which fields are private, per collection
MESSAGE_FIELDS = ("subject", "body", "body_html", "body_css", "flag_words")
MAILBOX_FIELDS = ("subject", "snippet")
REPORT_FIELDS = ("subject", "note")


def _seal_value(value):
    if isinstance(value, list):
        return [crypto.seal(v) if isinstance(v, str) else v for v in value]
    return crypto.seal(value)


def _seal_attachments(items):
    out = []
    for a in items or []:
        if isinstance(a, dict) and isinstance(a.get("filename"), str):
            a = {**a, "filename": crypto.seal(a["filename"])}
        out.append(a)
    return out


class SealedCollection:
    def __init__(self, collection, fields, kind=""):
        self._c = collection
        self._fields = fields
        self._kind = kind  # "message" / "mailbox" / "report"

    def __getattr__(self, name):          # count_documents, delete_one, create_index, name, ...
        return getattr(self._c, name)

    # ----- writing -----
    def _seal_fields(self, fields, unset=None):
        """Encrypted copy of a dict of top-level fields (a document or a $set)."""
        if not crypto.ENABLED or not isinstance(fields, dict):
            return fields
        out = dict(fields)
        if self._kind == "mailbox" and "search_text" in out:
            out["search_tokens"] = crypto.search_tokens(out.pop("search_text") or "")
            if unset is not None:
                unset["search_text"] = ""
        if self._kind == "message":
            if isinstance(out.get("body"), str) and not crypto.is_sealed(out["body"]):
                out["body_size"] = len(out["body"].encode("utf-8"))   # storage counts the real size
            if isinstance(out.get("subject"), str) and not crypto.is_sealed(out["subject"]):
                out["search_tokens"] = crypto.search_tokens(out["subject"])  # admin search by subject
            if "attachments" in out:
                out["attachments"] = _seal_attachments(out["attachments"])
        for name in self._fields:
            if name in out:
                out[name] = _seal_value(out[name])
        return out

    def _seal_update(self, update):
        if not crypto.ENABLED or not isinstance(update, dict):
            return update  # pipeline updates ([...]) are left as they are
        update = dict(update)
        unset = dict(update.get("$unset") or {})
        for op in ("$set", "$setOnInsert"):
            if op in update:
                update[op] = self._seal_fields(update[op], unset if op == "$set" else None)
        if unset:
            update["$unset"] = unset
        return update

    def insert_one(self, document, *args, **kwargs):
        sealed = self._seal_fields(document)
        result = self._c.insert_one(sealed, *args, **kwargs)
        if sealed is not document and "_id" in sealed:
            document["_id"] = sealed["_id"]  # like pymongo: the caller's dict gets its _id
        return result

    def insert_many(self, documents, *args, **kwargs):
        documents = list(documents)
        sealed = [self._seal_fields(d) for d in documents]
        result = self._c.insert_many(sealed, *args, **kwargs)
        for original, copy_ in zip(documents, sealed):
            if copy_ is not original and "_id" in copy_:
                original["_id"] = copy_["_id"]
        return result

    def update_one(self, filter, update, *args, **kwargs):
        return self._c.update_one(filter, self._seal_update(update), *args, **kwargs)

    def update_many(self, filter, update, *args, **kwargs):
        return self._c.update_many(filter, self._seal_update(update), *args, **kwargs)

    def replace_one(self, filter, replacement, *args, **kwargs):
        return self._c.replace_one(filter, self._seal_fields(replacement), *args, **kwargs)

    def find_one_and_update(self, filter, update, *args, **kwargs):
        return crypto.unseal_all(self._c.find_one_and_update(filter, self._seal_update(update), *args, **kwargs))

    # ----- reading -----
    def find(self, *args, **kwargs):
        return _OpenCursor(self._c.find(*args, **kwargs))

    def find_one(self, *args, **kwargs):
        return crypto.unseal_all(self._c.find_one(*args, **kwargs))

    def find_one_and_delete(self, *args, **kwargs):
        return crypto.unseal_all(self._c.find_one_and_delete(*args, **kwargs))

    def aggregate(self, *args, **kwargs):
        return _OpenCursor(self._c.aggregate(*args, **kwargs))

    @property
    def raw(self):
        """The real collection, without automatic encryption (used by encrypt_mail.py)."""
        return self._c


class _OpenCursor:
    """A cursor that decrypts every document it gives out. sort/skip/limit keep working."""

    def __init__(self, cursor):
        self._cursor = cursor

    def __getattr__(self, name):
        attr = getattr(self._cursor, name)
        if not callable(attr):
            return attr

        def call(*args, **kwargs):
            result = attr(*args, **kwargs)
            return self if result is self._cursor else result   # sort().skip().limit() chains
        return call

    def __iter__(self):
        for doc in self._cursor:
            yield crypto.unseal_all(doc)

    def __next__(self):
        return crypto.unseal_all(next(self._cursor))

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        close = getattr(self._cursor, "close", None)
        if close:
            close()


class _OpenFile:
    """A stored file whose read() gives the decrypted bytes."""

    def __init__(self, grid_out):
        self._f = grid_out
        self._data = None
        self._pos = 0

    def __getattr__(self, name):
        value = getattr(self._f, name)
        return crypto.unseal(value) if name == "filename" else value

    def read(self, size=-1):
        if self._data is None:
            self._data = crypto.unseal_bytes(self._f.read())
        end = len(self._data) if size is None or size < 0 else self._pos + size
        chunk = self._data[self._pos:end]
        self._pos += len(chunk)
        return chunk


class SealedFiles:
    """GridFS that encrypts files on put() and decrypts them on get().read().
    plain=True stores a file as it is (profile pictures, which are shown to everyone)."""

    def __init__(self, fs):
        self._fs = fs

    def __getattr__(self, name):          # delete, exists, find, ...
        return getattr(self._fs, name)

    def put(self, data, plain=False, **kwargs):
        if crypto.ENABLED and not plain:
            if isinstance(data, (bytes, bytearray)):
                data = crypto.seal_bytes(data)
            if isinstance(kwargs.get("filename"), str):
                kwargs["filename"] = crypto.seal(kwargs["filename"])
        return self._fs.put(data, **kwargs)

    def get(self, file_id):
        return _OpenFile(self._fs.get(file_id))

    @property
    def raw(self):
        return self._fs
