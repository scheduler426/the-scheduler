# FR 3.1.1 through FR 3.1.5 Verification Report

## Scope

This report audits the unit tests for:

- FR 3.1.1: Account registration
- FR 3.1.2: User login/authentication
- FR 3.1.3: User logout/session invalidation
- FR 3.1.4: Profile information update
- FR 3.1.5: Password recovery, including reset request and reset completion

The audit traces the actual CLI/menu flow, application dependency wiring, controllers, services, repositories, and DuckDB database layer.

## Application startup and wiring

The executable entry point is [scheduler/cli/main.py](/C:/Users/idont/Documents/ISU/IT%20426%20-%20Principles%20of%20Software%20Engineering/Scheduler/the-scheduler/scheduler/cli/main.py). It:

1. Creates `DuckDBConnection(db_path)`.
2. Calls `buildApplication(...)`.
3. Calls `buildCli(app)`.
4. Runs the CLI.

[buildApplication](/C:/Users/idont/Documents/ISU/IT%20426%20-%20Principles%20of%20Software%20Engineering/Scheduler/the-scheduler/scheduler/application.py) creates the real repositories and services once and injects them into the application controllers:

- `UserRepository(database)`
- `UserService(userRepo, hasher, emailService, ...)`
- `AuthenticationService(userRepo, sessionManager, hasher)`
- `PasswordRecoveryService(userRepo, resetTokenProvider, emailService, authTemplateFactory, hasher)`
- `UserController(userService, authService, sessionManager)`
- `AuthController(authService)`
- `PasswordRecoveryController(passwordRecoveryService)`

[buildCli](/C:/Users/idont/Documents/ISU/IT%20426%20-%20Principles%20of%20Software%20Engineering/Scheduler/the-scheduler/scheduler/cli/main.py) passes these real controller instances to `AuthMenu`, `ProfileMenu`, `GroupMenu`, `SchedulingMenu`, and `CLIApp`.

The real persistence implementation is [DuckDBConnection](/C:/Users/idont/Documents/ISU/IT%20426%20-%20Principles%20of%20Software%20Engineering/Scheduler/the-scheduler/scheduler/infrastructure/duckdb_connection.py), which creates the `users` table and is passed to [UserRepository](/C:/Users/idont/Documents/ISU/IT%20426%20-%20Principles%20of%20Software%20Engineering/Scheduler/the-scheduler/scheduler/repositories/user_repository.py). Repository SQL is executed through the `Database.sql(...)` contract implemented by DuckDB.

## Verification table

| Requirement | Actual application execution path | Tested classes/methods | Verification status |
|---|---|---|---|
| **FR 3.1.1: Account registration** | `main` -> `buildCli` -> [AuthMenu._handle_register_flow](/C:/Users/idont/Documents/ISU/IT%20426%20-%20Principles%20of%20Software%20Engineering/Scheduler/the-scheduler/scheduler/cli/auth_menu.py:67) -> [UserController.handleRegisterUser](/C:/Users/idont/Documents/ISU/IT%20426%20-%20Principles%20of%20Software%20Engineering/Scheduler/the-scheduler/scheduler/controllers/user_controller.py:26) -> [UserService.registerUser](/C:/Users/idont/Documents/ISU/IT%20426%20-%20Principles%20of%20Software%20Engineering/Scheduler/the-scheduler/scheduler/services/user_service.py:51) -> `UserRepository.findByEmail/save` -> DuckDB `users` table. | `UserService.registerUser`, `PasswordHasher.hash`, `UserRepository`, confirmation email/template, and `UserController.handleRegisterUser` through real-DuckDB tests. | **VERIFIED** |
| **FR 3.1.2: User login/authentication** | `main` -> `buildCli` -> [AuthMenu._handle_login_flow](/C:/Users/idont/Documents/ISU/IT%20426%20-%20Principles%20of%20Software%20Engineering/Scheduler/the-scheduler/scheduler/cli/auth_menu.py:54) -> [AuthController.handleLogin](/C:/Users/idont/Documents/ISU/IT%20426%20-%20Principles%20of%20Software%20Engineering/Scheduler/the-scheduler/scheduler/controllers/auth_controller.py:21) -> [AuthenticationService.login](/C:/Users/idont/Documents/ISU/IT%20426%20-%20Principles%20of%20Software%20Engineering/Scheduler/the-scheduler/scheduler/services/authentication_service.py:33) -> `UserRepository.findByEmail` -> `PasswordHasher.verify` -> `SessionManager.createSession`. | `AuthenticationService.login`, `AuthController.handleLogin`, `UserRepository.findByEmail`, `PasswordHasher.verify`, `SessionManager.createSession`, and real-DuckDB login tests. | **VERIFIED** |
| **FR 3.1.3: User logout/session invalidation** | [CLIApp logout action](/C:/Users/idont/Documents/ISU/IT%20426%20-%20Principles%20of%20Software%20Engineering/Scheduler/the-scheduler/scheduler/cli/cli_app.py:54) -> [AuthController.handleLogout](/C:/Users/idont/Documents/ISU/IT%20426%20-%20Principles%20of%20Software%20Engineering/Scheduler/the-scheduler/scheduler/controllers/auth_controller.py:26) -> `AuthenticationService.requireSession` -> [AuthenticationService.logout](/C:/Users/idont/Documents/ISU/IT%20426%20-%20Principles%20of%20Software%20Engineering/Scheduler/the-scheduler/scheduler/services/authentication_service.py:40) -> [SessionManager.removeSession](/C:/Users/idont/Documents/ISU/IT%20426%20-%20Principles%20of%20Software%20Engineering/Scheduler/the-scheduler/scheduler/infrastructure/session_manager.py:65). | `AuthController.handleLogout`, `AuthenticationService.logout`, `SessionManager.removeSession/isSessionActive`, and real-DuckDB logout tests. | **VERIFIED** |
| **FR 3.1.4: Profile information update** | [ProfileMenu._handle_view_and_update_profile](/C:/Users/idont/Documents/ISU/IT%20426%20-%20Principles%20of%20Software%20Engineering/Scheduler/the-scheduler/scheduler/cli/profile_menu.py:109) -> [UserController.handleUpdateProfile](/C:/Users/idont/Documents/ISU/IT%20426%20-%20Principles%20of%20Software%20Engineering/Scheduler/the-scheduler/scheduler/controllers/user_controller.py:35) -> `AuthenticationService.requireSession` -> [UserService.updateProfileData](/C:/Users/idont/Documents/ISU/IT%20426%20-%20Principles%20of%20Software%20Engineering/Scheduler/the-scheduler/scheduler/services/user_service.py:68) -> [UserRepository.save/update SQL](/C:/Users/idont/Documents/ISU/IT%20426%20-%20Principles%20of%20Software%20Engineering/Scheduler/the-scheduler/scheduler/repositories/user_repository.py:53) -> DuckDB `users` table. | `UserController.checkProfileEmail/handleUpdateProfile`, `UserService.updateProfileData/prepareProfileEmail`, `UserRepository.save`, `AuthenticationService.requireSession`, and real-DuckDB profile tests. | **VERIFIED** |
| **FR 3.1.5: Password recovery** | [AuthMenu._handle_recovery_flow](/C:/Users/idont/Documents/ISU/IT%20426%20-%20Principles%20of%20Software%20Engineering/Scheduler/the-scheduler/scheduler/cli/auth_menu.py:83) -> [PasswordRecoveryController](/C:/Users/idont/Documents/ISU/IT%20426%20-%20Principles%20of%20Software%20Engineering/Scheduler/the-scheduler/scheduler/controllers/password_recovery_controller.py:15) -> [PasswordRecoveryService.requestResetLink/completePasswordReset](/C:/Users/idont/Documents/ISU/IT%20426%20-%20Principles%20of%20Software%20Engineering/Scheduler/the-scheduler/scheduler/services/password_recovery_service.py:39) -> `UserRepository.findByEmail/findById/save`, `TokenProvider.generate/getPayload`, email/template, and `PasswordHasher.hash`. | Reset controller methods, reset service request/completion, token validation, repository save, email/template, and hasher behavior. Real-DuckDB and printed-token coverage exists. | **VERIFIED** |

## Discrepancies

- The dedicated FR unit tests use mocks and therefore do not prove constructor wiring by themselves. The real-DuckDB D1 tests prove that wiring by constructing `Application` with `buildApplication(DuckDBConnection(":memory:"), ...)` and invoking the real controllers.
- Registration is already covered through the real application in [tests/test_d1_5.py](/C:/Users/idont/Documents/ISU/IT%20426%20-%20Principles%20of%20Software%20Engineering/Scheduler/the-scheduler/tests/test_d1_5.py), so a duplicate real-service registration test would not add coverage.
- Registration and profile menu dispatch are already covered in [tests/test_field_prompts.py](/C:/Users/idont/Documents/ISU/IT%20426%20-%20Principles%20of%20Software%20Engineering/Scheduler/the-scheduler/tests/test_field_prompts.py).
- Login, forgot/reset password, and logout menu dispatch were not directly represented in focused CLI tests before this report's recommended additions.
- No tested class or method was found to be a disconnected implementation with no corresponding production call path.

## Main execution-path coverage

All five functional requirements have their main execution paths represented:

- FR 3.1.1 has menu, controller, service, repository, and DuckDB-backed coverage.
- FR 3.1.2 has menu/controller coverage plus service, repository, hasher, and session coverage.
- FR 3.1.3 has controller/service/session coverage plus logout menu coverage.
- FR 3.1.4 has menu/controller/service/repository coverage plus real-DuckDB profile update coverage.
- FR 3.1.5 has menu/controller/service/token/email/repository coverage plus real reset completion coverage.

## Recommended test additions

1. Add explicit login menu dispatch coverage verifying `handleLogin` receives the normalized email and password and stores the returned token.
2. Add explicit password-recovery menu coverage verifying the request and reset completion actions reach the corresponding controller methods.
3. Add explicit logout menu coverage verifying `_show_main_menu` calls `handleLogout` with the active token and clears local session state.
4. Retain the existing real-DuckDB registration test because it already closes the real-service/controller wiring gap identified in the unit-only tests.
5. Retain separate reset-request and reset-completion tests because they exercise distinct production responsibilities.

## Test execution

- The newly added login, recovery request, recovery completion, and logout menu dispatch tests passed.
- The existing FR 3.1.1 through FR 3.1.5 DuckDB-backed tests passed.
- Combined focused result: **37 passed**.
- The complete suite was also run: **372 passed, 145 failed**.
- The failures are dominated by an existing `TimeSlot` constructor defect in [scheduler/domain/time_slot.py](/C:/Users/idont/Documents/ISU/IT%20426%20-%20Principles%20of%20Software%20Engineering/Scheduler/the-scheduler/scheduler/domain/time_slot.py): `repeatUntil` is referenced in the constructor body but is not declared in the constructor signature. This broad scheduling/profile failure was outside the FR 1–5 test scope and was not modified during this report-and-test task.
