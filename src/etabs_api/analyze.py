from typing import Union


__all__ = ['Analyze']


class Analyze:
    def __init__(
                self,
                SapModel=None,
                etabs=None,
                ):
        if not SapModel:
            self.etabs = etabs
            self.SapModel = etabs.SapModel
        else:
            self.SapModel = SapModel

    def set_load_cases_to_analyze(self, load_cases='all_load_cases'):
        if load_cases == "all_load_cases":
            self.SapModel.Analyze.SetRunCaseFlag('all_load_cases', True, True)
            return
        self.SapModel.Analyze.SetRunCaseFlag('all_load_cases', False, True)
        all_load_case = self.SapModel.Analyze.GetCaseStatus()[1]
        if not isinstance(load_cases, (list, tuple, set)):
            load_cases = [load_cases]
        for lc in load_cases:
            if lc in all_load_case:
                self.SapModel.Analyze.SetRunCaseFlag(lc, True) 
    
    def change_run_status_of_load_cases(self,
        load_cases: Union[list, None]=None,
        run_flag=True,
        ):
        all_load_cases = self.SapModel.Analyze.GetCaseStatus()[1]
        if load_cases is None:
            load_cases = all_load_cases
        for lc in load_cases:
            if lc in all_load_cases:
                self.SapModel.Analyze.SetRunCaseFlag(lc, run_flag)

    def create_analysis_model(self) -> int:
        return self.SapModel.Analyze.CreateAnalysisModel()

    def delete_results(self, name: str = '', all_: bool = True) -> int:
        return self.SapModel.Analyze.DeleteResults(name, all_)

    def get_active_dof(self):
        '''Returns list of 6 booleans [UX, UY, UZ, RX, RY, RZ].'''
        ret = self.SapModel.Analyze.GetActiveDOF()
        if ret[-1] != 0:
            return None
        return list(ret[0])

    def set_active_dof(self, dof: list) -> int:
        '''dof: list of 6 booleans [UX, UY, UZ, RX, RY, RZ].'''
        return self.SapModel.Analyze.SetActiveDOF(dof)

    def get_case_status(self):
        '''Returns (names, status_codes) for all load cases.'''
        ret = self.SapModel.Analyze.GetCaseStatus()
        if ret[-1] != 0:
            return None
        return list(ret[1]), list(ret[2])

    def get_run_case_flag(self):
        '''Returns (names, run_flags) for all load cases.'''
        ret = self.SapModel.Analyze.GetRunCaseFlag()
        if ret[-1] != 0:
            return None
        return list(ret[1]), list(ret[2])

    def set_run_case_flag(self, name: str, run: bool, all_: bool = False) -> int:
        '''Set run flag for a load case. If all_=True, name is ignored.'''
        return self.SapModel.Analyze.SetRunCaseFlag(name, run, all_)

    def run_analysis(self) -> int:
        return self.SapModel.Analyze.RunAnalysis()

    def get_solver_option(self):
        '''Returns solver options tuple.'''
        ret = self.SapModel.Analyze.GetSolverOption_2()
        if ret[-1] != 0:
            return None
        return ret[:-1]

    def set_solver_option(self, solver_type: int, solver_process_type: int,
                          num_threads: int = 0, auto_detect_memory: bool = True,
                          memory_mb: int = 256, stiffness_type: int = 1) -> int:
        return self.SapModel.Analyze.SetSolverOption_2(solver_type, solver_process_type,
                                                        num_threads, auto_detect_memory,
                                                        memory_mb, stiffness_type)

    def merge_analysis_results(self, file_name: str) -> int:
        return self.SapModel.Analyze.MergeAnalysisResults(file_name)
