#!/usr/bin/env python3
"""
PyQt5 GUI frontend for the interactive restructurer pipeline.
Provides visual interface for all pipeline phases, human input, and file management.
"""

from __future__ import annotations

import json
import sys
import threading
import queue
import subprocess
import tempfile
import shutil
from pathlib import Path
from typing import Optional, Callable

from PyQt5.QtWidgets import (
    QApplication, QMainWindow, QWidget, QVBoxLayout, QHBoxLayout,
    QPushButton, QTextEdit, QListWidget, QListWidgetItem, QLabel,
    QComboBox, QLineEdit, QFileDialog, QSplitter, QTabWidget,
    QProgressBar, QMessageBox, QInputDialog, QGroupBox, QGridLayout,
    QCheckBox, QSpinBox, QScrollArea, QFrame
)
from PyQt5.QtCore import (
    Qt, QThread, pyqtSignal, QTimer, QSize, QProcess, QEventLoop
)
from PyQt5.QtGui import (
    QFont, QTextCursor, QColor, QPalette, QIcon, QSyntaxHighlighter,
    QTextCharFormat, QRegExpValidator
)

# Import the pipeline components
sys.path.insert(0, str(Path(__file__).parent.parent))

from orchestrator.runner import (
    main as pipeline_main, State, PHASES, SYSTEM_PROMPT,
    _build_initial_message, compact_transcript, run_phase
)
from orchestrator.tools import TOOLS, READ_TOOLS, DOCS_TOOLS, CODE_TOOLS, CONTROL_TOOLS
from orchestrator.bundle import BUNDLE_MODULES, detect_and_run_bundle
from llms import get_client


class PipelineWorker(QThread):
    """Worker thread to run pipeline phases without blocking the GUI."""

    # Signals
    phase_started = pyqtSignal(str)
    phase_completed = pyqtSignal(str, str)  # phase_name, summary
    phase_rejected = pyqtSignal(str, str)   # phase_name, feedback

    llm_output = pyqtSignal(str)  # Text output from LLM

    tool_called = pyqtSignal(str, str, str)  # tool_type, tool_name, args_json
    tool_result = pyqtSignal(str, str, str)  # tool_name, result_type, result_content

    code_changed = pyqtSignal(str, str)  # action, path
    docs_changed = pyqtSignal(str, str)  # action, path

    command_requested = pyqtSignal(str, str, str)  # commands, reason, tool_id
    question_requested = pyqtSignal(str, str)  # question, tool_id

    gate_check_requested = pyqtSignal(str, str)  # phase_name, summary

    error_occurred = pyqtSignal(str)
    pipeline_finished = pyqtSignal()
    state_exists = pyqtSignal(str)  # Emit when existing state is found

    def __init__(self, root_path: str, instructions_path: str,
                 llm_client_name: str, model: Optional[str] = None,
                 skip_bundle: bool = False, keep_turns: int = 5,
                 resume: bool = False):
        super().__init__()
        self.root_path = root_path
        self.instructions_path = instructions_path
        self.llm_client_name = llm_client_name
        self.model = model
        self.skip_bundle = skip_bundle
        self.keep_turns = keep_turns
        self.resume = resume

        # Communication queue for human input
        self.input_queue = queue.Queue()
        self.current_tool_id = None

        # Control flags
        self.paused = False
        self.stopped = False

    def run(self):
        """Main worker thread execution."""
        try:
            root = Path(self.root_path).resolve()
            instr_dir = Path(self.instructions_path).resolve()

            # Setup paths
            state_path = root / ".qv-pipeline" / "state.json"
            condensed_dir = root / ".qv-pipeline" / "condensed"
            state_path.parent.mkdir(exist_ok=True)

            # Initialize or load state
            if state_path.exists():
                if self.resume:
                    # Resume from existing state
                    with open(state_path) as f:
                        state = State(**json.load(f))
                    self.llm_output.emit(f"[pipeline] Resuming from existing state. Completed phases: {', '.join(state.completed_phases)}\n")
                else:
                    # Ask user what to do
                    self.state_exists.emit(str(state_path))
                    reply = self._request_input(
                        f"Existing state found at {state_path}. Do you want to:\n"
                        f"- 'overwrite' to start fresh\n"
                        f"- 'resume' to continue from where you left off",
                        input_type="text"
                    )
                    if reply.lower() in ("resume", "r", "yes", "y"):
                        with open(state_path) as f:
                            state = State(**json.load(f))
                        self.llm_output.emit(f"[pipeline] Resuming from existing state. Completed phases: {', '.join(state.completed_phases)}\n")
                    else:
                        state = State()
                        state.save(state_path)
                        self.llm_output.emit("[pipeline] Starting fresh, overwriting existing state.\n")
            else:
                state = State()
                state.save(state_path)

            # Run bundle if needed
            if not self.skip_bundle:
                self.llm_output.emit("[pipeline] Running bundler for orientation files...")
                try:
                    detect_and_run_bundle(root, condensed_dir)
                except Exception as e:
                    self.error_occurred.emit(f"Bundle error: {e}")

            # Initialize LLM client
            llm = get_client(self.llm_client_name, model=self.model)

            # Process phases
            for phase_name, instr_filename in PHASES:
                if self.stopped:
                    break

                if phase_name in state.completed_phases:
                    self.llm_output.emit(f"[skip] {phase_name} already complete\n")
                    continue

                instr_file = instr_dir / instr_filename
                if not instr_file.exists():
                    self.error_occurred.emit(f"Missing instruction file: {instr_file}")
                    break

                # Run phase with custom handling
                self._run_phase_gui(
                    phase_name, instr_file, root, llm, state,
                    state_path, self.keep_turns, condensed_dir
                )

                if self.stopped:
                    break

            self.pipeline_finished.emit()

        except Exception as e:
            self.error_occurred.emit(f"Pipeline error: {str(e)}")
            import traceback
            traceback.print_exc()

    def _run_phase_gui(self, phase_name, instr_file, root, llm, state,
                       state_path, keep_turns, condensed_dir):
        """Run a single phase with GUI interaction."""

        self.phase_started.emit(phase_name)

        # Initialize transcript
        if state.current_phase != phase_name or not state.transcript:
            state.current_phase = phase_name
            initial_msg = _build_initial_message(
                phase_name, instr_file, root,
                state.completed_phases, condensed_dir
            )
            state.transcript = [{"role": "user", "content": initial_msg}]
            state.save(state_path)

        while not self.stopped:
            # Check for pauses
            while self.paused and not self.stopped:
                self.msleep(100)

            if self.stopped:
                break

            # Get LLM response
            try:
                self.llm_output.emit(f"[pipeline] Getting LLM response for {phase_name}...\n")
                resp = llm.chat(
                    SYSTEM_PROMPT,
                    compact_transcript(state.transcript, keep_turns),
                    TOOLS
                )
            except Exception as e:
                self.error_occurred.emit(f"LLM error: {e}")
                break

            # Process response
            assistant_blocks = []
            text_parts = []
            tool_uses = []

            for block in resp.content:
                if block.type == "text":
                    assistant_blocks.append({"type": "text", "text": block.text})
                    text_parts.append(block.text)
                elif block.type == "tool_use":
                    assistant_blocks.append({
                        "type": "tool_use",
                        "id": block.id,
                        "name": block.name,
                        "input": block.input
                    })
                    tool_uses.append(block)

            state.transcript.append({"role": "assistant", "content": assistant_blocks})

            # Emit text output
            full_text = "\n".join(text_parts)
            if full_text.strip():
                self.llm_output.emit(full_text)

            if not tool_uses:
                # No tools called - prompt LLM to continue
                state.transcript.append({
                    "role": "user",
                    "content": "Please use the available tools to make progress on this phase."
                })
                state.save(state_path)
                continue

            # Process tool calls
            tool_results = []
            phase_complete = False

            for tu in tool_uses:
                if self.stopped:
                    break

                tool_name = tu.name
                tool_input = tu.input

                # Emit tool call
                tool_type = self._get_tool_type(tool_name)
                self.tool_called.emit(tool_type, tool_name, json.dumps(tool_input, indent=2))

                try:
                    if tool_name in CONTROL_TOOLS:
                        if tool_name == "complete_phase":
                            # Gate check
                            summary = tool_input.get("summary", "No summary")
                            self.gate_check_requested.emit(phase_name, summary)

                            approved = self._request_input(
                                f"Approve phase '{phase_name}'?\nSummary: {summary}",
                                input_type="yesno"
                            )

                            if approved == "yes":  # Explicit check for 'yes'
                                phase_complete = True
                                tool_results.append({
                                    "type": "tool_result",
                                    "tool_use_id": tu.id,
                                    "content": f"Phase approved: {summary}"
                                })
                            else:
                                feedback = self._request_input(
                                    "What needs to change?",
                                    input_type="text"
                                )
                                state.transcript.append({
                                    "role": "user",
                                    "content": f"Gate rejected. Feedback: {feedback}"
                                })
                                state.save(state_path)
                                break

                        elif tool_name == "ask_question":
                            question = tool_input["question"]
                            self.question_requested.emit(question, tu.id)
                            answer = self._request_input(question, input_type="text")

                            tool_results.append({
                                "type": "tool_result",
                                "tool_use_id": tu.id,
                                "content": f"Human response: {answer}"
                            })

                        elif tool_name == "run_command":
                            commands = tool_input["commands"]
                            reason = tool_input.get("reason", "")
                            self.command_requested.emit(commands, reason, tu.id)

                            # Request command execution
                            output = self._request_input(
                                f"Run command: {commands}\nReason: {reason}",
                                input_type="command"
                            )

                            if output != "SKIP":
                                try:
                                    proc = subprocess.run(
                                        commands, shell=True,
                                        capture_output=True, text=True,
                                        timeout=120, cwd=str(root)
                                    )
                                    output = proc.stdout + proc.stderr
                                except subprocess.TimeoutExpired:
                                    output = "Command timed out (>120s)"
                                except Exception as e:
                                    output = f"Command error: {e}"

                            tool_results.append({
                                "type": "tool_result",
                                "tool_use_id": tu.id,
                                "content": f"Command output:\n{output[:50000]}"
                            })

                        elif tool_name == "set_test_command":
                            test_cmd = tool_input["command"]
                            test_path = root / ".qv-pipeline" / "test_command.txt"
                            test_path.parent.mkdir(parents=True, exist_ok=True)
                            test_path.write_text(test_cmd)
                            tool_results.append({
                                "type": "tool_result",
                                "tool_use_id": tu.id,
                                "content": f"Test command saved: {test_cmd}"
                            })

                    elif tool_name in READ_TOOLS:
                        result = self._execute_tool(tool_name, tool_input, root)
                        tool_results.append({
                            "type": "tool_result",
                            "tool_use_id": tu.id,
                            "content": result
                        })

                    elif tool_name in DOCS_TOOLS:
                        result = self._execute_tool(tool_name, tool_input, root)
                        tool_results.append({
                            "type": "tool_result",
                            "tool_use_id": tu.id,
                            "content": result
                        })
                        # Track docs changes
                        path = tool_input.get("path", "")
                        if path:
                            self.docs_changed.emit(tool_name, path)

                    elif tool_name in CODE_TOOLS:
                        result = self._execute_tool(tool_name, tool_input, root)
                        tool_results.append({
                            "type": "tool_result",
                            "tool_use_id": tu.id,
                            "content": result
                        })
                        # Track code changes
                        path = tool_input.get("path", tool_input.get("from", "unknown"))
                        self.code_changed.emit(tool_name, path)

                        # Auto-run tests if configured
                        test_cmd_path = root / ".qv-pipeline" / "test_command.txt"
                        if test_cmd_path.exists():
                            try:
                                test_cmd = test_cmd_path.read_text().strip()
                                proc = subprocess.run(
                                    test_cmd, shell=True, capture_output=True,
                                    text=True, timeout=120, cwd=str(root)
                                )
                                if proc.returncode == 0:
                                    result += "\n\nTests passed."
                                else:
                                    stderr_tail = (proc.stderr or proc.stdout)[-2000:]
                                    result += f"\n\nTests failed (exit {proc.returncode}):\n{stderr_tail}"
                            except Exception as e:
                                result += f"\n\nCould not run tests: {e}"

                    else:
                        result = self._execute_tool(tool_name, tool_input, root)
                        tool_results.append({
                            "type": "tool_result",
                            "tool_use_id": tu.id,
                            "content": result
                        })

                    # Emit tool result
                    self.tool_result.emit(tool_name, "result", result[:50000])

                except Exception as e:
                    error_msg = f"Error executing {tool_name}: {str(e)}"
                    self.error_occurred.emit(error_msg)
                    tool_results.append({
                        "type": "tool_result",
                        "tool_use_id": tu.id,
                        "content": f"ERROR: {error_msg}"
                    })

            # Save results and state
            if tool_results:  # Only append if we have results
                state.transcript.append({"role": "user", "content": tool_results})
                state.save(state_path)

            if phase_complete:
                # Re-bundle for certain phases
                if phase_name in ("03-stabilization", "04-refactoring", "05-production-hardening"):
                    if not self.skip_bundle:
                        self.llm_output.emit("[pipeline] Rebundling orientation files...")
                        try:
                            detect_and_run_bundle(root, condensed_dir)
                        except Exception as e:
                            self.error_occurred.emit(f"Rebundle error: {e}")

                state.completed_phases.append(phase_name)
                state.current_phase = None
                state.transcript = []
                state.save(state_path)

                self.phase_completed.emit(phase_name, tool_input.get("summary", ""))
                break

    def _get_tool_type(self, tool_name: str) -> str:
        """Categorize tool for UI display."""
        if tool_name in READ_TOOLS:
            return "read"
        elif tool_name in DOCS_TOOLS:
            return "docs"
        elif tool_name in CODE_TOOLS:
            return "code"
        elif tool_name in CONTROL_TOOLS:
            return "control"
        return "unknown"

    def _execute_tool(self, tool_name: str, args: dict, root: Path) -> str:
        """Execute a pipeline tool and return result."""
        from orchestrator.tools import run_tool
        return run_tool(tool_name, args, root)

    def _request_input(self, prompt: str, input_type: str = "text") -> str:
        """Request input from GUI thread."""
        self.current_tool_id = input_type
        event = {
            "type": "input_request",
            "prompt": prompt,
            "input_type": input_type
        }
        self.input_queue.put(event)

        # Wait for response with timeout
        while not self.stopped:
            try:
                response = self.input_queue.get(timeout=0.1)
                if response.get("type") == "input_response":
                    return response.get("value", "")
                elif response.get("type") == "stop":
                    raise InterruptedError("Pipeline stopped")
            except queue.Empty:
                continue
            except InterruptedError:
                break

        if self.stopped:
            raise InterruptedError("Pipeline stopped")

        return ""  # Default return if something went wrong

    def provide_input(self, value: str):
        """Provide input from GUI thread."""
        self.input_queue.put({
            "type": "input_response",
            "value": value
        })

    def stop(self):
        """Stop pipeline execution."""
        self.stopped = True
        self.paused = False
        # Clear the queue to unblock any waiting _request_input calls
        while not self.input_queue.empty():
            try:
                self.input_queue.get_nowait()
            except queue.Empty:
                break
        self.input_queue.put({"type": "stop"})

    def pause(self):
        """Pause pipeline execution."""
        self.paused = True

    def resume(self):
        """Resume pipeline execution."""
        self.paused = False


class LogHighlighter(QSyntaxHighlighter):
    """Syntax highlighter for the log output."""

    def __init__(self, parent=None):
        super().__init__(parent)

        # Define formats
        self.formats = {
            'phase': self._make_format(QColor('#9b59b6'), bold=True),
            'llm_output': self._make_format(QColor('#bdc3c7')),
            'tool_read': self._make_format(QColor('#3498db')),
            'tool_docs': self._make_format(QColor('#2ecc71')),
            'tool_code': self._make_format(QColor('#e67e22')),
            'tool_control': self._make_format(QColor('#e74c3c')),
            'success': self._make_format(QColor('#27ae60')),
            'error': self._make_format(QColor('#c0392b')),
            'command': self._make_format(QColor('#1abc9c')),
            'question': self._make_format(QColor('#f39c12')),
        }

        # Define rules
        self.rules = [
            (r'=== PHASE: .* ===', self.formats['phase']),
            (r'\[read\].*', self.formats['tool_read']),
            (r'\[docs\].*', self.formats['tool_docs']),
            (r'\[code\].*', self.formats['tool_code']),
            (r'\[control\].*', self.formats['tool_control']),
            (r'\[command\].*', self.formats['command']),
            (r'\[ask\].*', self.formats['question']),
            (r'SUCCESS:.*', self.formats['success']),
            (r'ERROR:.*', self.formats['error']),
            (r'✅.*', self.formats['success']),
            (r'❌.*', self.formats['error']),
        ]

    def _make_format(self, color, bold=False):
        fmt = QTextCharFormat()
        fmt.setForeground(color)
        if bold:
            fmt.setFontWeight(QFont.Bold)
        return fmt

    def highlightBlock(self, text):
        import re
        for pattern, fmt in self.rules:
            for match in re.finditer(pattern, text):
                start = match.start()
                length = match.end() - start
                self.setFormat(start, length, fmt)


class MainWindow(QMainWindow):
    """Main PyQt window for the interactive restructurer."""

    def __init__(self):
        super().__init__()

        self.worker: Optional[PipelineWorker] = None
        self.root_path = ""
        self.instructions_path = ""

        # Define custom fonts as instance attributes so they persist
        self.console_font = QFont("Consolas", 10)
        self.console_font.setStyleHint(QFont.Monospace)

        self.ui_font = QFont("Segoe UI", 10)
        self.ui_font.setStyleHint(QFont.SansSerif)

        self.init_ui()
        self.setup_connections()

    def init_ui(self):
        """Initialize the user interface."""
        self.setWindowTitle("Interactive Restructurer - Vibe-Code to Production")
        self.setGeometry(100, 100, 1600, 1000)
        self.resize(1000, 800)

        # Set the application font globally
        app = QApplication.instance()
        if app:
            app.setFont(self.ui_font)

        # Set dark theme with explicit font specifications
        self.setStyleSheet("""
            QMainWindow {
                background-color: #1e1e1e;
            }
            QWidget {
                background-color: #2d2d2d;
                color: #d4d4d4;
                font-family: 'Segoe UI', 'Helvetica Neue', Arial, sans-serif;
                font-size: 14px;
            }
            QTextEdit, QListWidget {
                background-color: #1e1e1e;
                border: 1px solid #555555;
                border-radius: 4px;
                padding: 4px;
                font-family: 'Consolas', 'Courier New', monospace;
                font-size: 14px;
            }
            QGroupBox {
                font-weight: bold;
                border: 2px solid #555555;
                border-radius: 6px;
                margin-top: 12px;
                padding-top: 20px;
                font-size: 14px;
            }
            QTabWidget::pane {
                border: 1px solid #555555;
                background-color: #1e1e1e;
            }
            QTabBar::tab {
                background-color: #2d2d2d;
                color: #999999;
                padding: 8px 16px;
                margin-right: 2px;
                font-size: 14px;
            }
            QTabBar::tab:selected {
                background-color: #1e1e1e;
                color: #569cd6;
            }
            QComboBox, QSpinBox, QLineEdit {
                background-color: #1e1e1e;
                border: 1px solid #555555;
                border-radius: 3px;
                padding: 4px;
                font-size: 14px;
            }
            QLabel {
                font-size: 14px;
            }
            QPushButton {
                font-size: 14px;
                padding: 6px 12px;
            }
            QScrollBar:vertical {
                background-color: #1e1e1e;
                width: 12px;
            }
            QScrollBar::handle:vertical {
                background-color: #555555;
                border-radius: 6px;
                min-height: 20px;
            }
            QProgressBar {
                border: 1px solid #555555;
                border-radius: 3px;
                text-align: center;
                font-size: 14px;
            }
            QProgressBar::chunk {
                background-color: #569cd6;
                border-radius: 3px;
            }
        """)

        # Central widget
        central_widget = QWidget()
        self.setCentralWidget(central_widget)

        # Main layout
        main_layout = QVBoxLayout(central_widget)

        # Top bar - Configuration
        config_group = QGroupBox("Configuration")
        config_layout = QGridLayout()

        # LLM Selection
        config_layout.addWidget(QLabel("LLM Client:"), 0, 0)
        self.llm_combo = QComboBox()
        self.llm_combo.addItems(["claude", "gemini", "llmgateway", "dummy", "webchat"])
        config_layout.addWidget(self.llm_combo, 0, 1)

        config_layout.addWidget(QLabel("Model:"), 0, 2)
        self.model_input = QLineEdit()
        self.model_input.setPlaceholderText("auto-detect")
        config_layout.addWidget(self.model_input, 0, 3)

        # Project root
        config_layout.addWidget(QLabel("Project Root:"), 1, 0)
        self.root_path_layout = QHBoxLayout()
        self.root_path_input = QLineEdit()
        self.root_path_input.setReadOnly(True)
        self.root_path_layout.addWidget(self.root_path_input)
        root_browse_btn = QPushButton("Browse...")
        root_browse_btn.clicked.connect(self.browse_root)
        self.root_path_layout.addWidget(root_browse_btn)
        config_layout.addLayout(self.root_path_layout, 1, 1, 1, 3)

        # Instructions path
        config_layout.addWidget(QLabel("Instructions:"), 2, 0)
        self.instr_path_layout = QHBoxLayout()
        self.instr_path_input = QLineEdit()
        self.instr_path_input.setReadOnly(True)
        self.instr_path_layout.addWidget(self.instr_path_input)
        instr_browse_btn = QPushButton("Browse...")
        instr_browse_btn.clicked.connect(self.browse_instructions)
        self.instr_path_layout.addWidget(instr_browse_btn)
        config_layout.addLayout(self.instr_path_layout, 2, 1, 1, 3)

        # Auto-detect default instructions folder next to the script
        default_instr = Path(__file__).parent / "instructions"
        if default_instr.is_dir():
            self.instr_path_input.setText(str(default_instr))
            self.instructions_path = str(default_instr)

        # Options
        options_layout = QHBoxLayout()
        self.skip_bundle_checkbox = QCheckBox("Skip Bundle")
        self.skip_bundle_checkbox.setChecked(False)
        options_layout.addWidget(self.skip_bundle_checkbox)

        self.resume_checkbox = QCheckBox("Resume from state")
        self.resume_checkbox.setChecked(False)
        options_layout.addWidget(self.resume_checkbox)

        options_layout.addWidget(QLabel("Keep Turns:"))
        self.keep_turns_spin = QSpinBox()
        self.keep_turns_spin.setRange(1, 50)
        self.keep_turns_spin.setValue(5)
        options_layout.addWidget(self.keep_turns_spin)

        config_layout.addLayout(options_layout, 3, 0, 1, 4)

        # Control buttons
        control_layout = QHBoxLayout()

        self.start_button = QPushButton("▶ Start Pipeline")
        self.start_button.clicked.connect(self.start_pipeline)
        control_layout.addWidget(self.start_button)

        self.pause_button = QPushButton("⏸ Pause")
        self.pause_button.setObjectName("pauseButton")
        self.pause_button.clicked.connect(self.pause_pipeline)
        self.pause_button.setEnabled(False)
        control_layout.addWidget(self.pause_button)

        self.stop_button = QPushButton("⏹ Stop")
        self.stop_button.setObjectName("stopButton")
        self.stop_button.clicked.connect(self.stop_pipeline)
        self.stop_button.setEnabled(False)
        control_layout.addWidget(self.stop_button)

        config_layout.addLayout(control_layout, 4, 0, 1, 4)

        config_group.setLayout(config_layout)
        main_layout.addWidget(config_group)

        # Progress bar
        self.progress_bar = QProgressBar()
        self.progress_bar.setMaximum(len(PHASES))
        self.progress_bar.setValue(0)
        main_layout.addWidget(self.progress_bar)

        # Main content area - Splitter with multiple panels
        main_splitter = QSplitter(Qt.Horizontal)

        # Left panel - Log output
        left_panel = QWidget()
        left_layout = QVBoxLayout(left_panel)
        left_layout.setContentsMargins(0, 0, 0, 0)

        # Phase status tabs
        self.phase_tabs = QTabWidget()

        # Log tab
        log_tab = QWidget()
        log_layout = QVBoxLayout(log_tab)
        self.log_output = QTextEdit()
        self.log_output.setReadOnly(True)
        # Set font directly on the widget (takes precedence over stylesheet)
        self.log_output.setFont(self.console_font)
        self.log_highlighter = LogHighlighter(self.log_output.document())
        log_layout.addWidget(self.log_output)
        self.phase_tabs.addTab(log_tab, "Pipeline Log")

        # Tool calls tab
        tools_tab = QWidget()
        tools_layout = QVBoxLayout(tools_tab)
        self.tool_calls_list = QListWidget()
        # Set font directly on the widget
        self.tool_calls_list.setFont(self.console_font)
        tools_layout.addWidget(self.tool_calls_list)
        self.phase_tabs.addTab(tools_tab, "Tool Calls")

        left_layout.addWidget(self.phase_tabs)

        # Human input area
        self.input_group = QGroupBox("Human Input")
        self.input_group.setEnabled(True)  # Always enabled, but buttons show/hide
        input_layout = QVBoxLayout()

        self.input_prompt_label = QLabel("No input required")
        self.input_prompt_label.setWordWrap(True)
        # Set font for prompt label
        self.input_prompt_label.setFont(self.ui_font)
        input_layout.addWidget(self.input_prompt_label)

        self.input_text = QTextEdit()
        self.input_text.setMaximumHeight(100)
        self.input_text.setFont(self.console_font)
        input_layout.addWidget(self.input_text)

        input_buttons = QHBoxLayout()

        self.input_submit_btn = QPushButton("Submit")
        self.input_submit_btn.clicked.connect(lambda: self.submit_input(None))
        input_buttons.addWidget(self.input_submit_btn)

        self.input_yes_btn = QPushButton("Yes / Approve")
        self.input_yes_btn.setObjectName("approveButton")
        self.input_yes_btn.clicked.connect(lambda: self.submit_input("yes"))
        input_buttons.addWidget(self.input_yes_btn)

        self.input_no_btn = QPushButton("No / Reject")
        self.input_no_btn.setObjectName("rejectButton")
        self.input_no_btn.clicked.connect(lambda: self.submit_input("no"))
        input_buttons.addWidget(self.input_no_btn)

        self.input_run_btn = QPushButton("Run Command")
        self.input_run_btn.clicked.connect(lambda: self.submit_input("run"))
        input_buttons.addWidget(self.input_run_btn)

        input_layout.addLayout(input_buttons)
        self.input_group.setLayout(input_layout)
        left_layout.addWidget(self.input_group)

        # Initially hide all input widgets
        self.hide_all_input_widgets()

        main_splitter.addWidget(left_panel)

        # Right panel - Files and docs
        right_panel = QWidget()
        right_layout = QVBoxLayout(right_panel)
        right_layout.setContentsMargins(0, 0, 0, 0)

        right_tabs = QTabWidget()

        # Changed files tab
        files_tab = QWidget()
        files_layout = QVBoxLayout(files_tab)

        self.changed_files_list = QListWidget()
        self.changed_files_list.itemDoubleClicked.connect(self.open_changed_file)
        self.changed_files_list.setFont(self.console_font)
        files_layout.addWidget(QLabel("Changed Code Files (double-click to open):"))
        files_layout.addWidget(self.changed_files_list)

        self.file_content_view = QTextEdit()
        self.file_content_view.setReadOnly(True)
        self.file_content_view.setFont(self.console_font)
        files_layout.addWidget(QLabel("File Content:"))
        files_layout.addWidget(self.file_content_view)

        right_tabs.addTab(files_tab, "Code Changes")

        # Docs tab
        docs_tab = QWidget()
        docs_layout = QVBoxLayout(docs_tab)

        self.docs_list = QListWidget()
        self.docs_list.itemDoubleClicked.connect(self.open_doc_file)
        self.docs_list.setFont(self.console_font)
        docs_layout.addWidget(QLabel("Documentation Files (double-click to open):"))
        docs_layout.addWidget(self.docs_list)

        self.doc_content_view = QTextEdit()
        self.doc_content_view.setReadOnly(True)
        self.doc_content_view.setFont(self.console_font)
        docs_layout.addWidget(QLabel("Document Content:"))
        docs_layout.addWidget(self.doc_content_view)

        right_tabs.addTab(docs_tab, "Documentation")

        right_layout.addWidget(right_tabs)

        main_splitter.addWidget(right_panel)

        # Set splitter sizes
        main_splitter.setSizes([800, 800])
        main_layout.addWidget(main_splitter)

    def hide_all_input_widgets(self):
        """Hide all input-related widgets."""
        self.input_prompt_label.setText("No input required")
        self.input_text.hide()
        self.input_text.clear()
        self.input_submit_btn.hide()
        self.input_yes_btn.hide()
        self.input_no_btn.hide()
        self.input_run_btn.hide()

    def setup_connections(self):
        """Setup signal/slot connections."""
        # Timer to check for worker input requests
        self.input_check_timer = QTimer()
        self.input_check_timer.timeout.connect(self.check_worker_input)
        self.input_check_timer.start(100)  # Check every 100ms

    def browse_root(self):
        """Browse for project root directory."""
        path = QFileDialog.getExistingDirectory(self, "Select Project Root")
        if path:
            self.root_path_input.setText(path)
            self.root_path = path

    def browse_instructions(self):
        """Browse for instructions directory."""
        path = QFileDialog.getExistingDirectory(self, "Select Instructions Directory")
        if path:
            self.instr_path_input.setText(path)
            self.instructions_path = path

    def start_pipeline(self):
        """Start the pipeline execution."""
        # Validate inputs
        if not self.root_path_input.text():
            QMessageBox.warning(self, "Error", "Please select a project root directory")
            return

        if not self.instr_path_input.text():
            QMessageBox.warning(self, "Error", "Please select an instructions directory")
            return

        # Disable start button, enable stop/pause
        self.start_button.setEnabled(False)
        self.pause_button.setEnabled(True)
        self.stop_button.setEnabled(True)

        # Clear previous output
        self.log_output.clear()
        self.tool_calls_list.clear()
        self.changed_files_list.clear()
        self.docs_list.clear()
        self.progress_bar.setValue(0)

        # Create worker
        self.worker = PipelineWorker(
            root_path=self.root_path_input.text(),
            instructions_path=self.instr_path_input.text(),
            llm_client_name=self.llm_combo.currentText(),
            model=self.model_input.text() or None,
            skip_bundle=self.skip_bundle_checkbox.isChecked(),
            keep_turns=self.keep_turns_spin.value(),
            resume=self.resume_checkbox.isChecked()
        )

        # Connect signals
        self.worker.phase_started.connect(self.on_phase_started)
        self.worker.phase_completed.connect(self.on_phase_completed)
        self.worker.llm_output.connect(self.on_llm_output)
        self.worker.tool_called.connect(self.on_tool_called)
        self.worker.code_changed.connect(self.on_code_changed)
        self.worker.docs_changed.connect(self.on_docs_changed)
        self.worker.command_requested.connect(self.on_command_requested)
        self.worker.question_requested.connect(self.on_question_requested)
        self.worker.gate_check_requested.connect(self.on_gate_check_requested)
        self.worker.error_occurred.connect(self.on_error)
        self.worker.pipeline_finished.connect(self.on_pipeline_finished)
        self.worker.state_exists.connect(self.on_state_exists)

        # Start worker
        self.worker.start()

        self.log_output.append("Pipeline started...\n")

    def on_state_exists(self, state_path):
        """Handle existing state file."""
        self.log_output.append(f"Found existing state at {state_path}\n")
        # The worker will handle this by requesting input
        # No need to do anything special here

    def pause_pipeline(self):
        """Pause/resume pipeline execution."""
        if self.worker:
            if self.worker.paused:
                self.worker.resume()
                self.pause_button.setText("⏸ Pause")
                self.log_output.append("▶ Pipeline resumed\n")
            else:
                self.worker.pause()
                self.pause_button.setText("▶ Resume")
                self.log_output.append("⏸ Pipeline paused\n")

    def stop_pipeline(self):
        """Stop pipeline execution."""
        if self.worker:
            reply = QMessageBox.question(
                self, "Confirm Stop",
                "Are you sure you want to stop the pipeline?",
                QMessageBox.Yes | QMessageBox.No
            )
            if reply == QMessageBox.Yes:
                self.worker.stop()
                self.worker.wait(1000)
                self.on_pipeline_finished()
                self.log_output.append("⏹ Pipeline stopped by user\n")

    def submit_input(self, preset: Optional[str] = None):
        """Submit human input to the worker."""
        if not self.worker:
            return

        if preset == "run":
            value = "RUN_COMMAND"
        elif preset in ("yes", "no"):
            value = preset
        else:
            value = self.input_text.toPlainText()

        self.worker.provide_input(value)

        # Hide all input widgets after submission
        self.hide_all_input_widgets()
        self.log_output.append(f"[human input submitted]\n")

    def check_worker_input(self):
        """Check if the worker is requesting human input."""
        if not self.worker or not hasattr(self.worker, 'input_queue'):
            return

        try:
            # Non-blocking check of the queue
            event = self.worker.input_queue.get_nowait()
            if event.get("type") == "input_request":
                prompt = event.get("prompt", "")
                input_type = event.get("input_type", "text")

                self.input_prompt_label.setText(prompt)
                self.input_prompt_label.setVisible(True)

                # Hide all input widgets first
                self.hide_all_input_widgets()

                # Show appropriate widgets based on input type
                if input_type == "yesno":
                    self.input_yes_btn.show()
                    self.input_no_btn.show()
                elif input_type == "command":
                    self.input_text.setText(prompt.split("Reason:")[0] if "Reason:" in prompt else prompt)
                    self.input_text.show()
                    self.input_submit_btn.show()
                    self.input_run_btn.show()
                else:  # text
                    self.input_text.show()
                    self.input_submit_btn.show()

            elif event.get("type") == "stop":
                # Worker is stopping, ignore
                pass
        except queue.Empty:
            # No input requested, that's fine
            pass

    # Worker signal handlers
    def on_phase_started(self, phase_name):
        """Handle phase started."""
        self.log_output.append(f"\n{'='*60}\n")
        self.log_output.append(f"=== PHASE: {phase_name} ===\n")
        self.log_output.append(f"{'='*60}\n\n")

        # Update progress
        phase_index = next(
            (i for i, (name, _) in enumerate(PHASES) if name == phase_name),
            0
        )
        self.progress_bar.setValue(phase_index)

    def on_phase_completed(self, phase_name, summary):
        """Handle phase completed."""
        self.log_output.append(f"\nPhase completed: {phase_name}\n")
        self.log_output.append(f"Summary: {summary}\n\n")

        # Update progress
        phase_index = next(
            (i for i, (name, _) in enumerate(PHASES) if name == phase_name),
            0
        )
        self.progress_bar.setValue(phase_index + 1)

    def on_llm_output(self, text):
        """Handle LLM text output."""
        self.log_output.append(text)
        self.log_output.append("\n")

        # Auto-scroll
        cursor = self.log_output.textCursor()
        cursor.movePosition(QTextCursor.End)
        self.log_output.setTextCursor(cursor)

    def on_tool_called(self, tool_type, tool_name, args_json):
        """Handle tool call."""
        icon = {
            "read": "📖",
            "docs": "📝",
            "code": "💻",
            "control": "🎮",
        }.get(tool_type, "🔧")

        item_text = f"{icon} [{tool_type}] {tool_name}"
        if len(args_json) < 100:
            item_text += f" - {args_json}"

        self.tool_calls_list.addItem(item_text)
        self.tool_calls_list.scrollToBottom()

        self.log_output.append(f"  {icon} [{tool_type}] {tool_name}\n")

    def on_code_changed(self, action, path):
        """Handle code file change."""
        item_text = f"{action}: {path}"
        self.changed_files_list.addItem(item_text)

        # Load file content
        full_path = Path(self.root_path_input.text()) / path
        if full_path.exists():
            try:
                with open(full_path, 'r') as f:
                    content = f.read(5000)
                self.file_content_view.setText(content)
            except Exception:
                pass

    def on_docs_changed(self, action, path):
        """Handle documentation change."""
        item_text = f"{action}: {path}"
        self.docs_list.addItem(item_text)

    def on_command_requested(self, commands, reason, tool_id):
        """Handle command execution request."""
        self.input_prompt_label.setText(
            f"Command requested:\n{commands}\n\nReason: {reason}"
        )
        self.input_text.setText(commands)
        self.input_text.show()
        self.input_submit_btn.show()
        self.input_run_btn.show()

    def on_question_requested(self, question, tool_id):
        """Handle question from LLM."""
        self.input_prompt_label.setText(f"Question: {question}")
        self.input_text.show()
        self.input_submit_btn.show()

    def on_gate_check_requested(self, phase_name, summary):
        """Handle gate check."""
        self.input_prompt_label.setText(
            f"Gate Check: Approve phase '{phase_name}'?\n\nSummary: {summary}"
        )
        self.input_yes_btn.show()
        self.input_no_btn.show()

    def on_error(self, error_msg):
        """Handle error."""
        self.log_output.append(f"\nERROR: {error_msg}\n")
        QMessageBox.critical(self, "Pipeline Error", error_msg)

    def on_pipeline_finished(self):
        """Handle pipeline completion."""
        self.start_button.setEnabled(True)
        self.pause_button.setEnabled(False)
        self.stop_button.setEnabled(False)
        self.pause_button.setText("⏸ Pause")
        self.progress_bar.setValue(len(PHASES))
        self.hide_all_input_widgets()

        self.log_output.append("\n" + "="*60 + "\n")
        self.log_output.append("Pipeline execution complete.\n")
        self.log_output.append("="*60 + "\n")

    def open_changed_file(self, item):
        """Open changed file in content viewer."""
        path = item.text().split(": ", 1)[-1]
        full_path = Path(self.root_path_input.text()) / path
        if full_path.exists():
            try:
                with open(full_path, 'r') as f:
                    content = f.read()
                self.file_content_view.setText(content)
            except Exception as e:
                self.file_content_view.setText(f"Error reading file: {e}")

    def open_doc_file(self, item):
        """Open documentation file in content viewer."""
        path = item.text().split(": ", 1)[-1]
        full_path = Path(self.root_path_input.text()) / path
        if full_path.exists():
            try:
                with open(full_path, 'r') as f:
                    content = f.read()
                self.doc_content_view.setText(content)
            except Exception as e:
                self.doc_content_view.setText(f"Error reading file: {e}")


def main():
    """Entry point for the GUI application."""
    app = QApplication(sys.argv)
    app.setApplicationName("Interactive Restructurer")
    app.setStyle('Fusion')

    window = MainWindow()
    window.show()

    sys.exit(app.exec_())


if __name__ == "__main__":
    main()
