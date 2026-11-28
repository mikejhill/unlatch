# UX Contract

Each row is a promise the window makes to the user. Every row has a journey
test in `tests/ux/` that cites its ID, drives real widgets, and asserts only
on what a user can observe. Add or update a row before changing visible
behavior.

| ID | Promise | Evidence |
| --- | --- | --- |
| UX-01 | With no targets, the window invites the user to drop files or folders, or add them with buttons. | `test_empty_window_invites_targets` |
| UX-02 | The window never freezes: a scan runs in the background, a progress page shows while it runs, and the window keeps responding. | `test_scan_runs_in_background` |
| UX-03 | When nothing holds the targets, the window says so plainly and that the user can now rename, move, or delete them. | `test_free_target_says_so` |
| UX-04 | Results list each holding program with its name, PID, and user, and each thing it holds with a plain-language kind. A headline states how many programs hold the targets. | `test_results_list_programs_and_holds` |
| UX-05 | Ending a program asks first, naming the program and PID. Cancel is the default, and cancelling changes nothing. | `test_end_process_asks_and_cancel_keeps_running` |
| UX-06 | After an action, the window scans again by itself and shows the new state. | `test_end_process_then_rescans` |
| UX-07 | When an action is refused (the program changed or Windows denied it), the reason is shown and the list is refreshed. | `test_refused_action_explains_and_refreshes` |
| UX-08 | When not running as administrator, a banner says some programs are hidden, and the status bar counts them. The banner is absent when elevated. | `test_visibility_banner_and_hidden_count` |
| UX-09 | Restart as administrator reopens on the same targets and closes this window; if the user declines the prompt, the window stays and says why. | `test_restart_elevated_keeps_targets`, `test_declined_elevation_keeps_window` |
| UX-10 | Every main action has a key: F5 refresh, Delete end process, Ctrl+F filter, Ctrl+C copy, Escape clears the filter and then closes. | `test_keyboard_shortcuts` |
| UX-11 | Typing in the filter hides programs whose name, PID, user, and paths do not contain the text. | `test_filter_hides_non_matching` |
| UX-12 | Files and folders can be added by dropping them or with the add buttons. Duplicates are ignored. A path that does not exist is reported in the status bar without a dialog. | `test_drop_adds_targets_and_reports_bad_paths` |
| UX-13 | Releasing a handle is an advanced action: it lives in the context menu, warns that the program may crash, and is unavailable for loaded modules. | `test_release_is_advanced_and_warns` |
| UX-14 | The selected program stays selected across a refresh. | `test_selection_survives_refresh` |
| UX-15 | Copy puts the selected program's details, or the whole report, on the clipboard as text. | `test_copy_details` |
| UX-16 | The title names the first target and how many more there are. | `test_title_names_targets` |
