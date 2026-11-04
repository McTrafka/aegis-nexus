# V11.1 implementation notes

- Catalog reads are organization-scoped and return published resources only.
- Existing write and publication permissions remain unchanged.
- The frontend uses same-origin cookie authentication through its nginx `/api/` proxy.
- No CORS exception or browser-side token storage was introduced.
- Frontend and API images run unprivileged with dropped capabilities and read-only filesystems.
- The frozen V1 API remains backward compatible; V11.1 changes are additive or frontend corrections.

