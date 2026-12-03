from typing import TYPE_CHECKING

from airflow_pydantic import BashTask, BashTaskArgs, ImportPath, SSHTask, SSHTaskArgs
from pydantic import Field, field_validator

from .model import CondaLibrary, GitRepo, LibraryList, PipLibrary

if TYPE_CHECKING:
    from airflow.providers.standard.operators.python import PythonOperator
else:
    from airflow_pydantic.airflow import PythonOperator

__all__ = (
    "InstallLibraryOperator",
    "InstallLibrarySSHOperator",
    "LibraryListSSHTask",
    "LibraryListSSHTaskArgs",
    "LibraryListTask",
    "LibraryListTaskArgs",
    "LibraryOperatorBase",
)


class LibraryOperatorBase(PythonOperator):
    def __init__(
        self,
        task_id: str,
        pip: list[PipLibrary],
        conda: list[CondaLibrary],
        git: list[GitRepo],
        operator,
        operator_command_arg,
        parallel: bool | None = False,
        command_prefix: str | None = "",
        **kwargs,
    ):
        self.pip = pip
        self.conda = conda
        self.git = git
        self.operator = operator
        self.parallel = parallel
        self._install_tasks = []
        if command_prefix:
            self.command_prefix = f"{command_prefix}\n"
        else:
            self.command_prefix = ""

        # Print info, run each git library, run each pip library
        info = []
        info.extend([f"Git library: {lib}" for lib in self.git])
        info.extend([f"Pip library: {lib}" for lib in self.pip])
        info.extend([f"Conda library: {lib}" for lib in self.conda])

        # Initialize self
        super().__init__(
            task_id=f"{task_id}-info",
            python_callable=lambda: print("\n".join(info)),
            dag=kwargs.get("dag", None),
        )

        # Setup deps
        last_command = self
        for git_repo in self.git:
            git_repo_clone_op = self.operator(
                task_id=f"{task_id}-{git_repo.name}-clone",
                **{operator_command_arg: f"{self.command_prefix}{git_repo.clone()}"},
                **kwargs,
            )
            # Bypass leaf routing while wiring internal tasks.
            PythonOperator.set_downstream(last_command, git_repo_clone_op)
            self._install_tasks.append(git_repo_clone_op)
            last_command = self if self.parallel else git_repo_clone_op

        for pip_lib in self.pip:
            pip_lib_install_op = self.operator(
                task_id=f"{task_id}-{pip_lib.name}-pip-install",
                **{operator_command_arg: f"{self.command_prefix}{pip_lib.install()}"},
                **kwargs,
            )
            # Bypass leaf routing while wiring internal tasks.
            PythonOperator.set_downstream(last_command, pip_lib_install_op)
            self._install_tasks.append(pip_lib_install_op)
            last_command = self if self.parallel else pip_lib_install_op

        for conda_lib in self.conda:
            conda_lib_install_op = self.operator(
                task_id=f"{task_id}-{conda_lib.name}-conda-install",
                **{operator_command_arg: f"{self.command_prefix}{conda_lib.install()}"},
                **kwargs,
            )
            # Bypass leaf routing while wiring internal tasks.
            PythonOperator.set_downstream(last_command, conda_lib_install_op)
            self._install_tasks.append(conda_lib_install_op)
            last_command = self if self.parallel else conda_lib_install_op

    @property
    def leaves(self):
        if not self._install_tasks:
            return [self]
        return self._install_tasks if self.parallel else self._install_tasks[-1:]

    def set_downstream(self, task_or_task_list=None, edge_modifier=None, *, other=None):
        if task_or_task_list is None:
            task_or_task_list = other
        elif other is not None:
            raise TypeError("Specify only one of task_or_task_list and other")
        if task_or_task_list is None:
            raise TypeError("Specify a downstream task or task list")
        for command in self.leaves:
            PythonOperator.set_downstream(command, task_or_task_list, edge_modifier=edge_modifier)


class InstallLibraryOperator(LibraryOperatorBase):
    _original = "airflow_common.library.task.InstallLibraryOperator"

    def __init__(
        self,
        task_id: str,
        pip: list[PipLibrary] | None = None,
        conda: list[CondaLibrary] | None = None,
        git: list[GitRepo] | None = None,
        parallel: bool | None = False,
        command_prefix: str | None = "",
        **kwargs,
    ):
        from airflow.providers.standard.operators.bash import BashOperator

        obj = LibraryListTaskArgs.model_validate(
            {"pip": pip or [], "conda": conda or [], "git": git or [], "parallel": parallel, "command_prefix": command_prefix}
        )

        super().__init__(
            task_id=task_id,
            pip=obj.pip,
            conda=obj.conda,
            git=obj.git,
            parallel=obj.parallel,
            command_prefix=obj.command_prefix,
            operator=BashOperator,
            operator_command_arg="bash_command",
            **kwargs,
        )


class InstallLibrarySSHOperator(LibraryOperatorBase):
    _original = "airflow_common.library.task.InstallLibrarySSHOperator"

    def __init__(
        self,
        task_id: str,
        pip: list[PipLibrary] | None = None,
        conda: list[CondaLibrary] | None = None,
        git: list[GitRepo] | None = None,
        parallel: bool | None = False,
        command_prefix: str | None = "",
        **kwargs,
    ):
        from airflow.providers.ssh.operators.ssh import SSHOperator

        obj = LibraryListSSHTaskArgs.model_validate(
            {"pip": pip or [], "conda": conda or [], "git": git or [], "parallel": parallel, "command_prefix": command_prefix}
        )
        super().__init__(
            task_id=task_id,
            pip=obj.pip,
            conda=obj.conda,
            git=obj.git,
            parallel=obj.parallel,
            command_prefix=obj.command_prefix,
            operator=SSHOperator,
            operator_command_arg="command",
            **kwargs,
        )


class LibraryListTaskArgs(BashTaskArgs, LibraryList): ...


class LibraryListSSHTaskArgs(SSHTaskArgs, LibraryList): ...


class LibraryListTask(BashTask, LibraryListTaskArgs):
    operator: ImportPath = Field(default="airflow_common.InstallLibraryOperator", validate_default=True)

    @field_validator("operator")
    @classmethod
    def validate_operator(cls, v: type) -> type:
        if not isinstance(v, type) and issubclass(v, InstallLibraryOperator):
            raise TypeError(f"operator must be 'airflow_common.InstallLibraryOperator', got: {v}")
        return v


class LibraryListSSHTask(SSHTask, LibraryListTaskArgs):
    operator: ImportPath = Field(default="airflow_common.InstallLibrarySSHOperator", validate_default=True)

    @field_validator("operator")
    @classmethod
    def validate_operator(cls, v: type) -> type:
        if not isinstance(v, type) and issubclass(v, InstallLibrarySSHOperator):
            raise TypeError(f"operator must be 'airflow_common.InstallLibrarySSHOperator', got: {v}")
        return v
