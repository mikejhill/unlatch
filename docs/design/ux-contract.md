# UX Contract

Each row is a promise the window makes to the user. Every row has a journey
test in `tests/ux/` that cites its ID, drives real widgets, and asserts only
on what a user can observe. Add or update a row before changing visible
behavior.

| ID | Promise | Evidence |
| --- | --- | --- |
| UX-01 | With no targets, the window invites the user to drop files or folders, or add them with buttons. | `test_empty_window_invites_targets` |
| UX-02 | The window never freezes: a scan runs in the background, a progress page shows while it runs, and the window keeps responding. | `test_scan_runs_in_background` |
| UX-03 | When nothing holds the targets, the window says so plainly, says the user can now rename, move, or delete them, and warns when hidden processes could still hold them. | `test_free_target_says_so` |
| UX-04 | The answer comes first: a headline names the target and how many processes hold it, above counts and timing. Results list each process with its icon, name, PID, and user, and each thing it holds with a plain-language kind. | `test_results_list_programs_and_holds` |
| UX-05 | Ending a program asks first, naming the program and PID. Cancel is the default, and cancelling changes nothing. | `test_end_process_asks_and_cancel_keeps_running` |
| UX-06 | After an action, the window scans again by itself and shows the new state. | `test_end_process_then_rescans` |
| UX-07 | When an action is refused (the program changed or Windows denied it), the reason is shown and the list is refreshed. | `test_refused_action_explains_and_refreshes` |
| UX-08 | When not running as administrator, a note under the answer says how many processes are hidden, why, and that they could also hold the items; its tooltip explains the remedy. The note is absent when elevated. | `test_visibility_banner_and_hidden_count` |
| UX-09 | Restart as administrator reopens on the same targets and closes this window; if the user declines the prompt, the window stays and says why. | `test_restart_elevated_keeps_targets`, `test_declined_elevation_keeps_window` |
| UX-10 | Every main action has a key: F5 refresh, Delete end process, Ctrl+F filter, Ctrl+C copy, Escape clears the filter and then closes. | `test_keyboard_shortcuts` |
| UX-11 | Typing in the filter hides programs whose name, PID, user, and paths do not contain the text. | `test_filter_hides_non_matching` |
| UX-12 | Files and folders can be added by dropping them or with Add. Duplicates are ignored. A path that does not exist is reported in the status bar without a dialog. | `test_drop_adds_targets_and_reports_bad_paths` |
| UX-13 | Closing a handle is an advanced action: it lives in the context menu as "Close this handle (advanced)", warns that the program may crash, and is unavailable for loaded modules and program files. | `test_release_is_advanced_and_warns` |
| UX-14 | The selected program stays selected across a refresh. | `test_selection_survives_refresh` |
| UX-15 | Ctrl+C copies the selected rows as text (or the whole report when nothing is selected). | `test_copy_details` |
| UX-16 | The title names the first target and how many more there are. | `test_title_names_targets` |
| UX-17 | A status icon beside the answer shows the outcome at a glance: a closed lock when held, an open lock when free. | `test_answer_icon_matches_the_outcome`, `test_free_target_shows_open_lock` |
| UX-18 | With nothing to check, the window shows only the invitation and one Add files or folders button. | `test_empty_window_offers_add_buttons` |
| UX-19 | The window follows Windows' light or dark app mode, including when it changes while open. | `test_follows_windows_color_scheme` |
| UX-20 | A failed check explains why and offers Try again, without repeating the message. | `test_failed_check_offers_retry` |
| UX-21 | Add (or Ctrl+O) opens one picker for files and folders. Its Add folder button adds every selected folder, or the folder on show when nothing is selected, so folders whose contents cannot be listed are added by selecting them; it is greyed out while a file is selected, or while a place with no folder path (This PC) is on show with nothing selected. | `test_add_opens_the_picker_for_files_and_folders`, `test_ctrl_o_opens_the_picker`, `tests/e2e/test_picker.py` |
| UX-22 | A selected or hovered row is one continuous band across every column and the branch area, and its expand chevron stays visible. | `test_selection_is_one_band` |
| UX-23 | End process acts on the process behind the selection; when a hold is selected, its process row is lightly highlighted so it is clear which process End acts on. | `test_holding_process_is_highlighted_with_its_holds` |
| UX-24 | Several processes can be selected (Ctrl or Shift); the button then reads "End processes (N)" and ends them after one confirmation that lists them. | `test_ends_several_selected_processes` |
| UX-25 | Expand all and Collapse all are one click away (and Ctrl+Plus, Ctrl+Minus). | `test_expand_and_collapse_all` |
| UX-26 | Copy cell copies the value under the pointer; copying a process with all its holds says so ("Copy WINWORD.EXE with all 3 holds"). | `test_copy_one_value_or_a_whole_process` |
| UX-27 | Each checked item has its own remove button; Clear removes them all. | `test_remove_one_target` |
| UX-28 | Dragging over the window shows what a drop will add ("Add 2 files and 1 folder") before release. | `test_drop_overlay_says_what_will_happen` |
| UX-29 | Unlatch has its own taskbar group and icon, separate from other Python apps. | `test_taskbar_identity` |
| UX-30 | The picker accepts files other programs have open (such as pagefile.sys) without a warning. | `tests/e2e/test_picker.py` |
| UX-31 | Left moves from a hold to its process in one press from any column (and collapses an open process); Right expands a process, then moves to its first hold. | `test_left_arrow_goes_to_the_process_in_one_press` |
| UX-32 | Checked items fit on one line; the rest collapse into a "+N more" chip at the end of that line, whose menu removes any of them. | `test_overflow_chip_ends_the_first_line` |
| UX-33 | The process list gets most of the window: the item and summary cards take one line each, rows are compact, and the status bar appears only while it has a message. A 920 x 600 window shows at least 14 rows. | `test_list_gets_most_of_the_window` |
| UX-34 | When processes are hidden, "Restart as administrator" is an outlined button with the Windows shield, not link text. | `test_restart_as_administrator_is_a_button` |
| UX-35 | Each handle row shows its handle value and what it may do ("Read, write"), so handles on the same path are told apart; hovering a hold or Copy details gives the full access mask, every right, and what Windows does not reveal. | `test_hold_rows_show_handle_value_and_access`, `test_copy_details_copies_everything_known` |
| UX-36 | Close handle says what it does and what it risks, in the menu tooltip and in the confirmation, which names the handle, path, and process. | `test_close_handle_explains_what_happens` |
| UX-37 | At the minimum window width, the headline, counts, and hidden-process note stay on one line each and end in an ellipsis when cut, with the full text in the tooltip; nothing is clipped. | `test_narrow_window_cuts_text_cleanly` |
| UX-38 | The window appears quickly after a launch from Explorer: psutil and the native scan layer load on the first scan's worker thread, after the window shows, and launch to visible window stays within budget. | `test_window_start_defers_heavy_modules`, `test_window_appears_within_budget` |
| UX-39 | When Close handle is not possible (a program file or a loaded module, or a process with no open handles), the disabled menu item says why in its own text, and its tooltip explains that only ending the process frees the item. | `test_unavailable_close_handle_says_why`, `test_release_is_advanced_and_warns` |
| UX-40 | Each process shows its command line, working folder, parent, start time, threads, handles, and memory: in its row tooltip, in Process details (context menu or Alt+Enter, with selectable fields and Copy), and in Copy details. Facts Windows refuses are left out, not shown empty. | `test_process_details_show_command_line_and_more`, `test_alt_enter_opens_process_details` |

## Visual Design

- **Hierarchy:** what is checked (target card), then the answer (summary card),
  then the evidence (the list). Actions sit where they apply: Refresh with the
  answer, End process with the list, Restart as administrator with the note
  about hidden processes.
- **Color carries meaning only:** brass for the primary action and links, red
  for ending a process, amber for held, green for free.
- **Icons** are original line glyphs drawn on a 24-unit grid in
  `unlatch.gui.icons`, tinted per theme; program icons come from Windows.
- **Themes** live in `unlatch.gui.theme`; both palettes keep body text at
  WCAG AA contrast against their surfaces.
- Review changes with `uv run poe ux-gallery`, which renders each state in
  light and dark into `docs/ux/gallery`.
