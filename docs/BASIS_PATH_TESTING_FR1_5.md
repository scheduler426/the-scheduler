# Basis-Path Testing: FR 3.1.1–3.1.5

## Scope and interpretation

This artifact describes the ten tests in [`tests/test_fr1_5_basis_path.py`](../tests/test_fr1_5_basis_path.py) and the seven production methods they invoke directly:

| Requirement | Production method | Test functions |
|---|---|---|
| FR 3.1.1 — Create user account | `UserService.registerUser` | `test_registerUser_success_hashes_saves_and_requests_confirmation_email`; `test_registerUser_duplicate_email_is_rejected_before_save_or_email` |
| FR 3.1.2 — Log in | `AuthenticationService.login` | `test_login_valid_password_creates_and_returns_session`; `test_login_wrong_password_rejects_authentication_without_creating_session` |
| FR 3.1.3 — Log out | `SessionManager.createSession`, `SessionManager.isSessionActive`, `SessionManager.removeSession` | `test_logout_active_session_is_removed`; `test_logout_missing_session_is_ignored_and_remains_inactive` |
| FR 3.1.4 — Update profile information | `UserService.updateProfileData` | `test_updateProfile_success_preserves_password_hash_and_reminder_fields`; `test_updateProfile_email_owned_by_another_account_is_rejected_without_save` |
| FR 3.1.5 — Recover password | `PasswordRecoveryService.requestResetLink` | `test_requestResetLink_registered_email_generates_and_requests_reset_email`; `test_requestResetLink_unknown_email_generates_and_sends_nothing` |

**Important scope limitation:** These are partial, test-observed CFGs, as requested. They are not complete method CFGs and their `V(G)` values are not the full McCabe complexity of the production methods. The tables record the tested traces only; they do not establish complete basis-path coverage. Outcomes inside collaborators are treated as opaque call-boundary outcomes, not as CFGs for those collaborator methods.

The annotated excerpts use the repository's current source line numbers. Each numbered code node maps to its statement or atomic predicate; a compound predicate is expanded into separately identified atomic expressions on the same physical source line. A shared numbered `EXIT` circle is an analysis boundary used to make the displayed graph's two formula calculations comparable. It is not a production statement, and no UML start/stop shapes or merge diamonds are used.

In the displayed partial graph, `P` counts only decision nodes for which both outcomes are represented by these tests. A predicate whose outcome is the same in every test trace is shown as a one-way flow node, not as an additional decision. All displayed branch edges are labeled `True` or `False`; ordinary sequential edges are unlabeled.

## FR 3.1.1 — Create user account

### `UserService.registerUser`

Source: [`scheduler/services/user_service.py`](../scheduler/services/user_service.py), lines 51–71.

```python
L51 [—] def registerUser(self, email: str, password: str, firstName: str, lastName: str) -> User:
L52 [—]     """Store a new user, email a confirmation, and return the saved row. The password is stored as a hash.
L53 [—]
L54 [—]     If the confirmation cannot be sent, the account is kept and MailDeliveryError is raised.
L55 [—]     """
L56 [N1]     email = normalizeIlstuEmail(email)
L57 [N2]     firstName = requirePersonName(firstName, "First name")
L58 [N3]     lastName = requirePersonName(lastName, "Last name")
L59 [N4]     self._ensureNewEmail(email)
L60 [N5]     requirePassword(password)
L61 [N6]     userId = self._userRepo.save(User(None, email, self._hasher.hash(password), firstName.strip(), lastName.strip()))
L62 [N7]     user = self._requireUser(userId)
L63 [N8]     try:
L64 [N8]         self._emailService.sendEmail(
L65 [N8]             user.email,
L66 [N8]             "Your scheduler account",
L67 [N8]             self._templateFactory.buildConfirmationEmail(user.firstName, user.email),
L68 [N8]         )
L69 [—]     except MailDeliveryError as error:
L70 [—]         raise MailDeliveryError(f"Account {userId} was created but the confirmation email was not sent") from error
L71 [N9]     return user
```

The duplicate-email test ends at the `_ensureNewEmail` call boundary: that collaborator outcome is represented as the observed `True` edge. The successful registration test follows the `False` edge and the normal confirmation-email route. The separate mail-delivery exception route is not represented because this test file does not exercise it.

```mermaid
flowchart TD
    n1((1)) --> n2((2))
    n2 --> n3((3))
    n3 --> n4((4))
    n4 -->|True| exit((10))
    n4 -->|False| n5((5))
    n5 --> n6((6))
    n6 --> n7((7))
    n7 --> n8((8))
    n8 --> n9((9))
    n9 --> exit
```

| Graph quantity | Count |
|---|---:|
| Nodes `N` (including shared `EXIT`) | 10 |
| Edges `E` | 10 |
| Represented decision nodes `P` | 1 |
| `V(G) = E - N + 2` | `10 - 10 + 2 = 2` |
| `V(G) = P + 1` | `1 + 1 = 2` |

| Observed path | Node sequence | Line sequence | Branch condition | Test function |
|---|---|---|---|---|
| Duplicate email | `1-2-3-4-10` | `56-57-58-59-EXIT` | `True`: uniqueness check rejects the address at the call boundary | `test_registerUser_duplicate_email_is_rejected_before_save_or_email` |
| Registration succeeds | `1-2-3-4-5-6-7-8-9-10` | `56-57-58-59-60-61-62-63:68-71-EXIT` | `False`: uniqueness check allows the address; confirmation send returns normally | `test_registerUser_success_hashes_saves_and_requests_confirmation_email` |

## FR 3.1.2 — Log in

### `AuthenticationService.login`

Source: [`scheduler/services/authentication_service.py`](../scheduler/services/authentication_service.py), lines 33–39.

```python
L33 [—] def login(self, email: str, password: str) -> UserSession:
L34 [—]     """Return a new session when the email and password match."""
L35 [N1]     user = self._userRepo.findByEmail((email or "").strip())
L36 [N2,N3]     if user is None or not self._hasher.verify(password, user.passwordHash):
L37 [N4]         raise PermissionError("Invalid email or password")
L38 [N5]     return self._sessionManager.createSession(user.userId)
```

Predicate expansion for line 36: `N2` is `user is None` (false in both tests); `N3` is `not self._hasher.verify(password, user.passwordHash)` (true for the wrong-password test, false for the successful test).

```mermaid
flowchart TD
    n1((1)) --> n2((2))
    n2 -->|False| n3((3))
    n3 -->|True| n4((4))
    n3 -->|False| n5((5))
    n4 --> exit((6))
    n5 --> exit
```

| Graph quantity | Count |
|---|---:|
| Nodes `N` (including shared `EXIT`) | 6 |
| Edges `E` | 6 |
| Represented decision nodes `P` | 1 |
| `V(G) = E - N + 2` | `6 - 6 + 2 = 2` |
| `V(G) = P + 1` | `1 + 1 = 2` |

| Observed path | Node sequence | Line sequence | Branch condition | Test function |
|---|---|---|---|---|
| Invalid password | `1-2-3-4-6` | `35-36(user is None=False)-36(not verify=True)-37-EXIT` | Known user; password verification fails | `test_login_wrong_password_rejects_authentication_without_creating_session` |
| Valid password | `1-2-3-5-6` | `35-36(user is None=False)-36(not verify=False)-38-EXIT` | Known user; password verification succeeds | `test_login_valid_password_creates_and_returns_session` |

## FR 3.1.3 — Log out

### `SessionManager.createSession`

Source: [`scheduler/infrastructure/session_manager.py`](../scheduler/infrastructure/session_manager.py), lines 32–44. The active-session logout test calls this method to set up its session.

```python
L32 [—] def createSession(self, userId: int) -> UserSession:
L33 [—]     """Sign a token for userId, store the session, and return a copy."""
L34 [N1]     now = datetime.now()
L35 [N2]     token = self._tokenProvider.generateToken(str(userId))
L36 [N3]     self._activeSessions[token] = UserSession(
L37 [N3]         userSessionId=str(uuid.uuid4()),
L38 [N3]         userId=userId,
L39 [N3]         token=token,
L40 [N3]         loginTime=now,
L41 [N3]         expiryTime=now + self._sessionDuration,
L42 [N3]     )
L43 [N4]     return replace(self._activeSessions[token])
```

```mermaid
flowchart TD
    n1((1)) --> n2((2))
    n2 --> n3((3))
    n3 --> n4((4))
    n4 --> exit((5))
```

| Graph quantity | Count |
|---|---:|
| Nodes `N` (including shared `EXIT`) | 5 |
| Edges `E` | 4 |
| Represented decision nodes `P` | 0 |
| `V(G) = E - N + 2` | `4 - 5 + 2 = 1` |
| `V(G) = P + 1` | `0 + 1 = 1` |

| Observed path | Node sequence | Line sequence | Branch condition | Test function |
|---|---|---|---|---|
| Create a session for logout setup | `1-2-3-4-5` | `34-35-36:42-43-EXIT` | No branch in this method | `test_logout_active_session_is_removed` |

### `SessionManager.isSessionActive`

Source: [`scheduler/infrastructure/session_manager.py`](../scheduler/infrastructure/session_manager.py), lines 51–63.

```python
L51 [—] def isSessionActive(self, token: str) -> bool:
L52 [—]     """True when the session exists, has not expired, and the token still validates.
L53 [—]
L54 [—]     A failed check removes the stored session.
L55 [—]     """
L56 [N1]     session = self._activeSessions.get(token)
L57 [N2]     if session is None:
L58 [N3]         return False
L59 [N4,N5]     if datetime.now() >= session.expiryTime or not self._tokenProvider.validateToken(token):
L60 [—]         self.removeSession(token)
L61 [—]         return False
L62 [N6]     return True
```

Predicate expansion for line 59: `N4` is `datetime.now() >= session.expiryTime`; `N5` is `not self._tokenProvider.validateToken(token)`. Both are false on the tested active-session route. The tests cover the missing-session and active-session outcomes; expired and invalid-token outcomes are not represented as branches here.

```mermaid
flowchart TD
    n1((1)) --> n2((2))
    n2 -->|True| n3((3))
    n2 -->|False| n4((4))
    n3 --> exit((7))
    n4 --> n5((5))
    n5 --> n6((6))
    n6 --> exit
```

| Graph quantity | Count |
|---|---:|
| Nodes `N` (including shared `EXIT`) | 7 |
| Edges `E` | 7 |
| Represented decision nodes `P` | 1 |
| `V(G) = E - N + 2` | `7 - 7 + 2 = 2` |
| `V(G) = P + 1` | `1 + 1 = 2` |

| Observed path | Node sequence | Line sequence | Branch condition | Test function |
|---|---|---|---|---|
| Session active | `1-2-4-5-6-7` | `56-57(False)-59(expired=False)-59(invalid=False)-62-EXIT` | Session exists; expiry and invalid-token predicates are false | `test_logout_active_session_is_removed` |
| Session absent | `1-2-3-7` | `56-57(True)-58-EXIT` | No session is stored for the token | `test_logout_active_session_is_removed`; `test_logout_missing_session_is_ignored_and_remains_inactive` |

### `SessionManager.removeSession`

Source: [`scheduler/infrastructure/session_manager.py`](../scheduler/infrastructure/session_manager.py), lines 70–73.

```python
L70 [—] def removeSession(self, token: str) -> None:
L71 [—]     """Forget the session. A missing token is ignored."""
L72 [N1]     self._activeSessions.pop(token, None)
```

The active-token and missing-token tests both execute the same `pop` statement; the absent key is handled by the `None` default.

```mermaid
flowchart TD
    n1((1)) --> exit((2))
```

| Graph quantity | Count |
|---|---:|
| Nodes `N` (including shared `EXIT`) | 2 |
| Edges `E` | 1 |
| Represented decision nodes `P` | 0 |
| `V(G) = E - N + 2` | `1 - 2 + 2 = 1` |
| `V(G) = P + 1` | `0 + 1 = 1` |

| Observed path | Node sequence | Line sequence | Branch condition | Test function |
|---|---|---|---|---|
| Remove existing or missing token | `1-2` | `72-EXIT` | No branch in this method; `pop` handles both key states | `test_logout_active_session_is_removed`; `test_logout_missing_session_is_ignored_and_remains_inactive` |

## FR 3.1.4 — Update profile information

### `UserService.updateProfileData`

Source: [`scheduler/services/user_service.py`](../scheduler/services/user_service.py), lines 73–89.

```python
L73 [—] def updateProfileData(self, userId: int, email: str, firstName: str, lastName: str, description: str = "") -> None:
L74 [—]     """Change the user's email, name, and bio. Raises when that email belongs to someone else."""
L75 [N1]     user = self._requireUser(userId)
L76 [N2]     email = self.prepareProfileEmail(userId, email)
L77 [N3]     validated_description = validateProfileDescription(description)
L78 [N4]     self._userRepo.save(
L79 [N4]         User(
L80 [N4]             userId,
L81 [N4]             email,
L82 [N4]             user.passwordHash,
L83 [N4]             firstName.strip(),
L84 [N4]             lastName.strip(),
L85 [N4]             user.allowEmailReminders,
L86 [N4]             validated_description,
L87 [N4]         )
L88 [N4]     )
```

The conflict test exits at the `prepareProfileEmail` call boundary; the successful test continues through validation and save. The uniqueness decision is inside that collaborator and is not expanded into its own method CFG here.

```mermaid
flowchart TD
    n1((1)) --> n2((2))
    n2 -->|True| exit((5))
    n2 -->|False| n3((3))
    n3 --> n4((4))
    n4 --> exit
```

| Graph quantity | Count |
|---|---:|
| Nodes `N` (including shared `EXIT`) | 5 |
| Edges `E` | 5 |
| Represented decision nodes `P` | 1 |
| `V(G) = E - N + 2` | `5 - 5 + 2 = 2` |
| `V(G) = P + 1` | `1 + 1 = 2` |

| Observed path | Node sequence | Line sequence | Branch condition | Test function |
|---|---|---|---|---|
| Email belongs to another account | `1-2-5` | `75-76-EXIT` | `True`: profile-email preparation rejects the conflicting address | `test_updateProfile_email_owned_by_another_account_is_rejected_without_save` |
| Profile update succeeds | `1-2-3-4-5` | `75-76-77-78:87-EXIT` | `False`: profile-email preparation accepts the address | `test_updateProfile_success_preserves_password_hash_and_reminder_fields` |

## FR 3.1.5 — Recover password

### `PasswordRecoveryService.requestResetLink`

Source: [`scheduler/services/password_recovery_service.py`](../scheduler/services/password_recovery_service.py), lines 38–54.

```python
L38 [—] def requestResetLink(self, email: str) -> None:
L39 [—]     """Email a reset token when the address has an account. Never raises for an unknown or bad address."""
L40 [N1]     email = (email or "").strip().lower()
L41 [N2]     local, _, domain = email.partition("@")
L42 [N3,N4]     if not local or "." not in domain:
L43 [—]         return
L44 [N5]     user = self._userRepo.findByEmail(email)
L45 [N6]     if user is None:
L46 [N7]         return
L47 [N8]     token = self._tokenProvider.generateToken(f"{self._PAYLOAD_PREFIX}{user.userId}")
L48 [N9]     try:
L49 [N9]         self._emailService.sendEmail(
L50 [N9]             user.email, "Reset your scheduler password", self._templateFactory.buildResetEmail(token)
L51 [N9]         )
L52 [—]     except MailDeliveryError:
L53 [—]         return
```

Predicate expansion for line 42: `N3` is `not local`; `N4` is `"." not in domain`. Both are false for the tested addresses. The registered-user and missing-user cases cover both outcomes of `user is None`; malformed-address and mail-delivery-error routes are not represented.

```mermaid
flowchart TD
    n1((1)) --> n2((2))
    n2 --> n3((3))
    n3 --> n4((4))
    n4 --> n5((5))
    n5 --> n6((6))
    n6 -->|True| n7((7))
    n6 -->|False| n8((8))
    n7 --> exit((10))
    n8 --> n9((9))
    n9 --> exit
```

| Graph quantity | Count |
|---|---:|
| Nodes `N` (including shared `EXIT`) | 10 |
| Edges `E` | 10 |
| Represented decision nodes `P` | 1 |
| `V(G) = E - N + 2` | `10 - 10 + 2 = 2` |
| `V(G) = P + 1` | `1 + 1 = 2` |

| Observed path | Node sequence | Line sequence | Branch condition | Test function |
|---|---|---|---|---|
| Unknown email | `1-2-3-4-5-6-7-10` | `40-41-42(not local=False, no dot=False)-44-45(True)-46-EXIT` | Valid email format; repository lookup returns no user | `test_requestResetLink_unknown_email_generates_and_sends_nothing` |
| Registered email | `1-2-3-4-5-6-8-9-10` | `40-41-42(not local=False, no dot=False)-44-45(False)-47-48:51-EXIT` | Valid email format; repository lookup returns a user | `test_requestResetLink_registered_email_generates_and_requests_reset_email` |

## Coverage limits

- The graphs deliberately omit untested outcomes, including unknown-user login, expired or invalid sessions, malformed reset addresses, and mail-delivery exceptions.
- `registerUser` duplicate rejection and profile-email conflict are observed at calls into collaborators. Their internal predicates are outside the seven directly invoked method bodies documented here.
- Repeated or shared node prefixes in the tables are observed test traces, not a claim that the ten tests constitute a complete independent basis set for the full methods.
- The displayed `V(G)` values are internally consistent for the partial graphs and their shared exit boundary only. Use full method CFGs, including untested branches, to report production-method cyclomatic complexity.
