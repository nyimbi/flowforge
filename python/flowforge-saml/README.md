# flowforge-saml

SAML 2.0 federation adapter for FlowForge hosts. Verifies signed POST-binding
assertions with `signxml`, checks issuer, audience, time conditions and
`InResponseTo` replay, and maps NameID and roles to a FlowForge `Principal`.

```python
from flowforge_saml import SamlConfig, SamlPrincipalExtractor

config = SamlConfig(
    issuer="https://sp.example",
    idp_entity_id="https://idp.example",
    idp_sso_url="https://idp.example/sso",
    idp_certificate_pem=certificate_pem,
    audience="flowforge",
)
extractor = SamlPrincipalExtractor(config)
```

See `docs/integrations-p3.md` for the federation surface.
