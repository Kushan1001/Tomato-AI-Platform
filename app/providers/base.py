from abc import ABC, abstractmethod

class BaseProvider(ABC):
    @abstractmethod
    async def chat(self, messages, model, stream = False, 
                   tools = None, tool_choice = None):
        pass


