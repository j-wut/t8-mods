// Minimal stand-in for UE4SS v3.0.1's RC::CppUserModBase, so this mod builds
// without MSVC's standard library. Only the layout and the virtual function
// order matter: the constructor and destructor come from UE4SS.dll, and every
// virtual is overridden by the mod, so no base virtuals are referenced.
//
// Real layout (MSVC x64): vptr, std::vector GUITabs (24 bytes), then five
// std::wstring members (32 bytes each): 192 bytes in total.
#pragma once

typedef unsigned long long size_t;

namespace RC
{
    namespace LuaMadeSimple { class Lua; }

    struct WStringViewStandIn { const wchar_t* data; size_t size; };
    struct LuaVectorStandIn;  // std::vector<LuaMadeSimple::Lua*>, only passed by reference

    class CppUserModBase
    {
      protected:
        void* GUITabs[3];          // std::vector<std::shared_ptr<GUI::GUITab>>
      public:
        unsigned char ModName[32]; // std::wstring x5
        unsigned char ModVersion[32];
        unsigned char ModDescription[32];
        unsigned char ModAuthors[32];
        unsigned char ModIntendedSDKVersion[32];

      public:
        __declspec(dllimport) CppUserModBase();
        __declspec(dllimport) virtual ~CppUserModBase();

        // Same declaration order and overload grouping as UE4SS, so MSVC's
        // vtable slots line up. Bodies live in the derived class.
        virtual void on_update() = 0;
        virtual void on_unreal_init() = 0;
        virtual void on_program_start() = 0;
        virtual void on_lua_start(WStringViewStandIn, LuaMadeSimple::Lua&, LuaMadeSimple::Lua&, LuaMadeSimple::Lua&,
                                  LuaVectorStandIn&) = 0;
        virtual void on_lua_start(LuaMadeSimple::Lua&, LuaMadeSimple::Lua&, LuaMadeSimple::Lua&, LuaVectorStandIn&) = 0;
        virtual void on_lua_stop(WStringViewStandIn, LuaMadeSimple::Lua&, LuaMadeSimple::Lua&, LuaMadeSimple::Lua&,
                                 LuaVectorStandIn&) = 0;
        virtual void on_lua_stop(LuaMadeSimple::Lua&, LuaMadeSimple::Lua&, LuaMadeSimple::Lua&, LuaVectorStandIn&) = 0;
        virtual void on_dll_load(WStringViewStandIn) = 0;
        virtual void render_tab() = 0;
    };

    static_assert(sizeof(CppUserModBase) == 192, "must match UE4SS v3.0.1 (MSVC x64)");
}
