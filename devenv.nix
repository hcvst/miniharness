{ pkgs, ... }:
{
  languages.python = {
    enable = true;
    package = pkgs.python312;
    uv.enable = true;
  };
}
