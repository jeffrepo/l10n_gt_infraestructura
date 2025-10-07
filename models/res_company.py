# -*- coding: utf-8 -*-

from odoo import models, fields, api
import xmlrpc.client

class ResCompany(models.Model):
    _inherit = 'res.company'

    old_id = fields.Integer(string="Antiguo id", copy=False, readonly=True)
    link = fields.Char(string="Link de la base de datos", copy=False, default=False)
    username = fields.Char(string="Usuario v15", default="", copy=False, tracking=True)
    password = fields.Char(string="Contraseña v15", copy=False)
    db = fields.Char(string="Base de datos v15", copy=False, default="")
    uid = fields.Char(string="uid", copy=False, default=False)
    
    def test_connection(self):
        """Función para probar la conexión con Odoo 15 usando XML-RPC"""
        for company in self:
            if not company.link or not company.username or not company.password or not company.db:
                raise models.ValidationError("Por favor, complete todos los campos: Link, db, Usuario y Contraseña")
            
            try:
                # Verificar y formatear la URL
                if not company.link.startswith(('http://', 'https://')):
                    link = 'http://' + company.link
                else:
                    link = company.link
                
                # Crear la conexión common
                common = xmlrpc.client.ServerProxy('{}/xmlrpc/2/common'.format(link))
                
                # Probar la conexión y autenticación
                uid = common.authenticate(company.db, company.username, company.password, {})
                print("uid", uid)
                
                if uid:
                    company.uid = uid
                    # Si la autenticación fue exitosa, probar también el objeto
                    models = xmlrpc.client.ServerProxy('{}/xmlrpc/2/object'.format(link))
                    print("models ", models)
                    
                    # Probar un método simple para verificar que todo funciona
                    user_name = models.execute_kw(
                        company.db, uid, company.password,
                        'res.users', 'read', [uid, ['name']]
                    )

                    print("user_name", user_name)
                    
                    return {
                        'type': 'ir.actions.client',
                        'tag': 'display_notification',
                        'params': {
                            'title': '✅ Conexión Exitosa',
                            'message': f'Conexión establecida correctamente. Usuario: {user_name[0]["name"]}',
                            'type': 'success',
                            'sticky': False,
                        }
                    }
                else:
                    raise models.ValidationError("❌ Error de autenticación: Usuario o contraseña incorrectos")
                    
            except xmlrpc.client.ProtocolError as e:
                if e.errcode == 404:
                    raise models.ValidationError("❌ Error: No se encontró el endpoint XML-RPC. Verifique que la URL sea correcta y que Odoo esté ejecutándose")
                else:
                    raise models.ValidationError(f"❌ Error de protocolo: {e.errcode} - {e.errmsg}")
                    
            except xmlrpc.client.Fault as e:
                raise models.ValidationError(f"❌ Error del servidor: {e.faultString}")
                
            except ConnectionRefusedError:
                raise models.ValidationError("❌ No se pudo conectar al servidor. Verifique que el servidor Odoo esté en ejecución y accesible")
                
            except Exception as e:
                raise models.ValidationError(f"❌ Error inesperado: {str(e)}")

    def get_odoo_connection(self):
        """
        Función que retorna la conexión XML-RPC autenticada
        Retorna: (uid, models) o None si hay error
        """
        for company in self:
            try:
                if not company.link or not company.username or not company.password or not company.db:
                    return None
                
                # Formatear URL
                if not company.link.startswith(('http://', 'https://')):
                    link = 'http://' + company.link
                else:
                    link = company.link
                
                # Autenticar
                common = xmlrpc.client.ServerProxy('{}/xmlrpc/2/common'.format(link))
                uid = common.authenticate(company.db, company.username, company.password, {})
                print("uid ", uid)
                if uid:
                    models = xmlrpc.client.ServerProxy('{}/xmlrpc/2/object'.format(link))
                    print("models ",models)
                    return uid, models
                else:
                    return None
                    
            except Exception:
                return None

    def call_odoo_method(self, model, method, args=None, kwargs=None):
        """
        Función genérica para llamar métodos en Odoo 15 via XML-RPC
        """
        for company in self:
            connection = self.get_odoo_connection()
            if not connection:
                raise models.ValidationError("No se pudo establecer la conexión con Odoo 15")
            
            uid, models = connection
            
            try:
                result = models.execute_kw(
                    company.db, uid, company.password,
                    model, method,
                    args or [],
                    kwargs or {}
                )
                return result
                
            except xmlrpc.client.Fault as e:
                raise models.ValidationError(f"Error en método {method}: {e.faultString}")
            except Exception as e:
                raise models.ValidationError(f"Error al ejecutar método: {str(e)}")