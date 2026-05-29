__all__ = ['Group']


class Group:
    def __init__(
                self,
                etabs=None,
                ):
        self.etabs = etabs
        self.SapModel = etabs.SapModel

    def names(self):
        return self.SapModel.GroupDef.GetNameList()[1]

    def add(self,
            name,
            remove: bool=False,
            ):
        names = self.names()
        if remove and name in names:
            self.SapModel.GroupDef.Delete(name)
        self.SapModel.GroupDef.SetGroup(name)

    def count(self) -> int:
        return self.SapModel.GroupDef.Count()

    def delete(self, name: str) -> int:
        return self.SapModel.GroupDef.Delete(name)

    def get_assignments(self, name: str):
        '''Returns (count, obj_types, obj_names) for all objects in the group.'''
        ret = self.SapModel.GroupDef.GetAssignments(name)
        if ret[-1] != 0:
            return 0, [], []
        return ret[0], list(ret[1]), list(ret[2])

    def get_name_list(self):
        ret = self.SapModel.GroupDef.GetNameList()
        if ret[-1] != 0:
            return []
        return list(ret[1])

    def get_group(self, name: str):
        '''Returns group properties (color, specified_4force, ...).'''
        ret = self.SapModel.GroupDef.GetGroup(name)
        if ret[-1] != 0:
            return None
        return ret[:-1]

    def set_group(self, name: str, color: int = -1, specified_4force: bool = True,
                  specified_4moments: bool = True, specified_mass: bool = True,
                  specified_weight: bool = True, specified_selections: bool = True,
                  specified_section_cuts: bool = True) -> int:
        return self.SapModel.GroupDef.SetGroup(name, color, specified_4force, specified_4moments,
                                                specified_mass, specified_weight,
                                                specified_selections, specified_section_cuts)
